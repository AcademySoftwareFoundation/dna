import { useEffect, useState } from 'react';
import { Button, Flex, Switch, Text, TextField } from '@radix-ui/themes';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { RecordingConfig } from '@dna/core';
import { apiHandler } from '../api';
import { useFeatureFlags } from '../contexts';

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
  /** Whether the meeting type chosen in General is In-Room. */
  inRoom: boolean;
}

/**
 * Where a user's recording clips are kept. Saved with its own button rather
 * than when the dialog closes, because the server can refuse a location and
 * the reason has to be shown next to the field.
 */
export function RecordingSettingsTab({
  userEmail,
  config,
  inRoom,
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

  const { recordingEnabled, recordingLocked, setRecordingEnabled } =
    useFeatureFlags();

  const trimmed = folder.trim();
  const changed = trimmed !== saved;

  return (
    <Flex direction="column" gap="3">
      <Flex
        align="center"
        justify="between"
        gap="4"
        pb="3"
        style={{ borderBottom: '1px solid var(--gray-a5)' }}
      >
        <div>
          <Text as="label" htmlFor="recording-enabled" size="2" weight="bold">
            Enable Feature
          </Text>
          <Text as="p" size="1" color="gray">
            Record reviews, with a live transcript, and offer the recording
            clips when publishing
            {recordingLocked
              ? `. ${recordingEnabled ? 'Enabled' : 'Disabled'} by pipeline configuration.`
              : ''}
          </Text>
          {!inRoom && (
            <Text as="p" size="1" color="amber" role="note">
              Only In-Room meetings can be recorded. Set Meeting Type to In-Room
              in General to turn this on.
            </Text>
          )}
        </div>
        <Switch
          id="recording-enabled"
          checked={recordingEnabled && inRoom}
          disabled={recordingLocked || !inRoom}
          onCheckedChange={setRecordingEnabled}
        />
      </Flex>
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
          disabled={!recordingEnabled || !inRoom}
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
