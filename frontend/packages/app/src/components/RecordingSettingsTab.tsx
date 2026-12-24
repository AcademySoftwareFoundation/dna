import { useEffect, useState } from 'react';
import { Button, Flex, Text, TextField } from '@radix-ui/themes';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { RecordingConfig } from '@dna/core';
import { apiHandler } from '../api';

/** The reason the server gave for refusing a location, if it gave one. */
function refusalReason(error: unknown): string {
  const detail = (error as { response?: { data?: { detail?: unknown } } })
    ?.response?.data?.detail;
  return typeof detail === 'string'
    ? detail
    : 'Could not save the recording location.';
}

interface RecordingSettingsTabProps {
  userEmail: string;
  config: RecordingConfig;
}

/**
 * Where a user's recording clips are kept. Saved with its own button rather
 * than when the dialog closes, because the server can refuse a location and
 * the reason has to be shown next to the field.
 */
export function RecordingSettingsTab({
  userEmail,
  config,
}: RecordingSettingsTabProps) {
  const queryClient = useQueryClient();
  const { data: settings } = useQuery({
    queryKey: ['userSettings', userEmail],
    queryFn: () => apiHandler.getUserSettings({ userEmail }),
    enabled: !!userEmail,
  });
  const saved = settings?.recording_folder ?? '';
  const [folder, setFolder] = useState(saved);
  useEffect(() => setFolder(saved), [saved]);

  const mutation = useMutation({
    mutationFn: (recording_folder: string) =>
      apiHandler.upsertUserSettings({ userEmail, data: { recording_folder } }),
    onSuccess: (result) => {
      queryClient.setQueryData(['userSettings', userEmail], result);
    },
  });

  const trimmed = folder.trim();
  const changed = trimmed !== saved;

  return (
    <Flex direction="column" gap="3">
      <div>
        <Text as="label" htmlFor="recording-folder" size="2" weight="medium">
          Recording location
        </Text>
        <Text as="p" size="1" color="gray" mt="1">
          {config.allow_any_path
            ? 'A folder on the computer running DNA. Give its full path.'
            : `A folder on the DNA server, inside ${config.root}.`}{' '}
          Leave empty to use {config.root}. Recordings and their clips stay
          there until someone deletes them by hand.
        </Text>
      </div>
      <Flex gap="2" align="center">
        <TextField.Root
          id="recording-folder"
          style={{ flex: 1 }}
          value={folder}
          placeholder={config.root}
          onChange={(e) => {
            setFolder(e.target.value);
            mutation.reset();
          }}
        />
        <Button
          disabled={!changed || mutation.isPending}
          onClick={() => mutation.mutate(trimmed)}
        >
          {mutation.isPending ? 'Saving...' : 'Save'}
        </Button>
      </Flex>
      {mutation.isError && (
        <Text as="p" size="1" color="red" role="alert">
          {refusalReason(mutation.error)}
        </Text>
      )}
      {mutation.isSuccess && !changed && (
        <Text as="p" size="1" color="gray" role="status">
          Saved. New recordings will go to {trimmed || config.root}.
        </Text>
      )}
    </Flex>
  );
}
