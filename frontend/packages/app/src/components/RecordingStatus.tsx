import styled from 'styled-components';
import { Button, Flex, Text, Tooltip } from '@radix-ui/themes';
import { describeRecording } from './recordingText';
import { useRetryRecordingCut, useSessionRecordings } from '../hooks';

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

const Box = styled.div`
  padding: 6px 8px;
  min-width: 0;
`;

interface RecordingStatusProps {
  sessionId: string | null | undefined;
  /** Show only the dot, with the rest in a tooltip. */
  collapsed?: boolean;
}

/**
 * State of the session's latest recording. Renders nothing when recording
 * is off or the session has never been recorded.
 */
export function RecordingStatus({
  sessionId,
  collapsed = false,
}: RecordingStatusProps) {
  const { data: recordings } = useSessionRecordings(sessionId);
  const retry = useRetryRecordingCut(sessionId);
  const latest = recordings[recordings.length - 1];
  if (!latest) return null;

  const { label, detail, color, pulse } = describeRecording(latest);

  if (collapsed) {
    return (
      <Tooltip content={`${label}. ${detail}`}>
        <Box role="status" aria-label={label}>
          <Dot $color={color} $pulse={pulse} />
        </Box>
      </Tooltip>
    );
  }

  return (
    <Box role="status">
      <Flex align="center" gap="2">
        <Dot $color={color} $pulse={pulse} />
        <Text size="2" weight="medium">
          {label}
        </Text>
        {latest.state === 'failed' && latest.segments.length === 0 && (
          <Button
            size="1"
            variant="soft"
            disabled={retry.isPending}
            onClick={() => retry.mutate(latest._id)}
          >
            Try again
          </Button>
        )}
      </Flex>
      <Text as="p" size="1" color="gray" mt="1">
        {detail}
      </Text>
      {retry.isError && (
        <Text as="p" size="1" color="red" mt="1" role="alert">
          Could not retry. The recording may have no media yet.
        </Text>
      )}
    </Box>
  );
}
