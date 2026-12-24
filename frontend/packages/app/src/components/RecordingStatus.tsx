import {
  useState,
  type ComponentPropsWithoutRef,
  type ComponentType,
} from 'react';
import styled from 'styled-components';
import { Button, Flex, Popover, Text } from '@radix-ui/themes';
import type { RecordingSession } from '@dna/core';
import { clipVersionName, describeRecording } from './recordingText';
import { ClipStrip, ClipThumbnail } from './RecordingClipThumbnail';
import { useRetryRecordingCut, useSessionRecordings } from '../hooks';
import { useRecordingConfig } from '../hooks/useRecordings';
import { useFeatureFlags } from '../contexts';

// @radix-ui/themes omits asChild from Popover.Trigger's types even though
// the underlying primitive supports it.
const PopoverTrigger = Popover.Trigger as ComponentType<
  ComponentPropsWithoutRef<typeof Popover.Trigger> & { asChild?: boolean }
>;

const Dot = styled.span<{ $color: string; $pulse: boolean }>`
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex-shrink: 0;
  background: ${({ $color }) => $color};
  animation: ${({ $pulse }) =>
    $pulse ? 'dna-recording-pulse 1.4s ease-in-out infinite' : 'none'};

  @keyframes dna-recording-pulse {
    50% {
      opacity: 0.35;
    }
  }
`;

// Matches the Transcription and Settings buttons it sits between.
const TriggerButton = styled.button`
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 0 14px;
  height: 32px;
  font-size: 13px;
  font-weight: 500;
  font-family: ${({ theme }) => theme.fonts.sans};
  color: ${({ theme }) => theme.colors.text.secondary};
  background: transparent;
  border: 1px solid ${({ theme }) => theme.colors.border.default};
  border-radius: ${({ theme }) => theme.radii.md};
  cursor: pointer;
  transition: all ${({ theme }) => theme.transitions.fast};
  white-space: nowrap;

  &:hover {
    background: ${({ theme }) => theme.colors.bg.surfaceHover};
    color: ${({ theme }) => theme.colors.text.primary};
    border-color: ${({ theme }) => theme.colors.border.strong};
  }
`;

// Matches the square buttons of the collapsed sidebar.
const CollapsedTriggerButton = styled.button`
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  width: 56px;
  height: 56px;
  gap: 8px;
  border: none;
  border-radius: ${({ theme }) => theme.radii.lg};
  background: transparent;
  color: ${({ theme }) => theme.colors.text.muted};
  font-family: ${({ theme }) => theme.fonts.sans};
  font-size: 10px;
  font-weight: 500;
  cursor: pointer;
  transition: all ${({ theme }) => theme.transitions.fast};

  &:hover {
    color: ${({ theme }) => theme.colors.text.primary};
  }
`;

const Panel = styled.div`
  display: flex;
  flex-direction: column;
  gap: 12px;
  width: 360px;
  max-width: 80vw;
`;

const NO_RECORDING = {
  label: 'No recording yet',
  detail: 'A recording started from the review player will show up here.',
  color: 'var(--gray-8)',
  pulse: false,
};

/** The clips of a recording, each with the version it shows. */
function RecordingClips({ recording }: { recording: RecordingSession }) {
  if (recording.segments.length === 0) return null;
  return (
    <ClipStrip aria-label="Recording clips">
      {recording.segments.map((segment) => (
        <ClipThumbnail
          key={`${segment.version_id}-${segment.clip_index}`}
          recordingId={recording._id}
          versionId={segment.version_id}
          clipIndex={segment.clip_index}
          duration={segment.end - segment.start}
          name={segment.name}
          published={Boolean(segment.published_version_id)}
          caption={clipVersionName(segment.name)}
        />
      ))}
    </ClipStrip>
  );
}

interface RecordingStatusProps {
  sessionId: string | null | undefined;
  /** The square button of the collapsed sidebar. */
  collapsed?: boolean;
}

/**
 * The Recording button of the sidebar footer. Its dot shows the state of the
 * session's latest recording; opening it shows that state in words and the
 * recording's clips. Renders nothing when recording is off, for the
 * deployment or for this user.
 */
export function RecordingStatus({
  sessionId,
  collapsed = false,
}: RecordingStatusProps) {
  const [open, setOpen] = useState(false);
  const { data: config } = useRecordingConfig();
  const { recordingEnabled } = useFeatureFlags();
  const { data: recordings } = useSessionRecordings(sessionId);
  const retry = useRetryRecordingCut(sessionId);
  if (config == null || !recordingEnabled) return null;

  const latest: RecordingSession | undefined =
    recordings[recordings.length - 1];
  const { label, detail, color, pulse } = latest
    ? describeRecording(latest)
    : NO_RECORDING;
  const canRetry = latest?.state === 'failed' && latest.segments.length === 0;
  const Trigger = collapsed ? CollapsedTriggerButton : TriggerButton;

  return (
    <Popover.Root open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Trigger type="button" aria-label={`Recording: ${label}`}>
          <Dot $color={color} $pulse={pulse} />
          {collapsed ? 'Rec' : 'Recording'}
        </Trigger>
      </PopoverTrigger>
      <Popover.Content side="top" align="center" sideOffset={8}>
        <Panel>
          <div role="status">
            <Flex align="center" gap="2">
              <Dot $color={color} $pulse={pulse} />
              <Text size="2" weight="medium">
                {label}
              </Text>
            </Flex>
            <Text as="p" size="1" color="gray" mt="1">
              {detail}
            </Text>
          </div>
          {canRetry && latest && (
            <Flex align="center" gap="2">
              <Button
                size="1"
                variant="soft"
                disabled={retry.isPending}
                onClick={() => retry.mutate(latest._id)}
              >
                Try again
              </Button>
              {retry.isError && (
                <Text size="1" color="red" role="alert">
                  Could not retry. The recording may have no media yet.
                </Text>
              )}
            </Flex>
          )}
          {latest && <RecordingClips recording={latest} />}
        </Panel>
      </Popover.Content>
    </Popover.Root>
  );
}
