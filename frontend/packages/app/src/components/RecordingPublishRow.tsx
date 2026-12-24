import styled from 'styled-components';
import { Checkbox, Flex, Text } from '@radix-ui/themes';
import type { RecordingClip } from '@dna/core';
import { ClipStrip, ClipThumbnail } from './RecordingClipThumbnail';
import { formatClipDuration, unpublishedClips } from './recordingText';

const Row = styled.div`
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 6px 0 4px;
`;

const Strip = styled(ClipStrip)`
  padding-left: 24px;
`;

interface VersionRecordingRowProps {
  /** Every recording clip of the version; the row is hidden when empty. */
  clips: RecordingClip[];
  checked: boolean;
  disabled?: boolean;
  onCheckedChange: (checked: boolean) => void;
}

/**
 * The "Recording" line of a version in the publish dialog: a checkbox for
 * whether to send the version's unpublished recording clips. Shows nothing
 * for a version with no clips, which is every version when recording is off.
 */
export function VersionRecordingRow({
  clips,
  checked,
  disabled = false,
  onCheckedChange,
}: VersionRecordingRowProps) {
  if (clips.length === 0) return null;

  const pending = unpublishedClips(clips);
  const nothingToSend = pending.length === 0;
  const counted = nothingToSend ? clips : pending;
  const length = formatClipDuration(
    counted.reduce((sum, clip) => sum + clip.duration, 0)
  );
  const count = `${counted.length} clip${counted.length !== 1 ? 's' : ''}`;
  const alreadySent = clips.length - pending.length;

  return (
    <Row>
      <Flex align="center" gap="2">
        <Checkbox
          aria-label="Include recording"
          checked={!nothingToSend && checked}
          disabled={disabled || nothingToSend}
          onCheckedChange={(c) => onCheckedChange(c === true)}
        />
        <Text
          size="2"
          weight="medium"
          color={nothingToSend ? 'gray' : undefined}
        >
          Recording
        </Text>
        <Text size="1" color="gray">
          {nothingToSend
            ? `${count}, already published`
            : `${count}, ${length}${
                alreadySent > 0 ? ` (${alreadySent} already published)` : ''
              }`}
        </Text>
      </Flex>
      <Strip aria-label="Recording clips">
        {clips.map((clip) => (
          <ClipThumbnail
            key={`${clip.recording_id}-${clip.clip_index}`}
            recordingId={clip.recording_id}
            versionId={clip.version_id}
            clipIndex={clip.clip_index}
            duration={clip.duration}
            name={clip.name}
            published={clip.published}
          />
        ))}
      </Strip>
    </Row>
  );
}
