import styled from 'styled-components';
import { Checkbox, Flex, Text } from '@radix-ui/themes';
import type { RecordingClip } from '@dna/core';
import { useRecordingClipThumbnail } from '../hooks/useRecordings';
import { formatClipDuration, unpublishedClips } from './recordingText';

const Row = styled.div`
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 6px 0 4px;
`;

const Strip = styled.ul`
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: 0;
  padding: 0 0 0 24px;
  list-style: none;
`;

const Frame = styled.li<{ $dimmed: boolean }>`
  position: relative;
  width: 112px;
  aspect-ratio: 16 / 9;
  overflow: hidden;
  border-radius: 4px;
  background: var(--gray-4);
  opacity: ${({ $dimmed }) => ($dimmed ? 0.5 : 1)};

  img {
    display: block;
    width: 100%;
    height: 100%;
    object-fit: cover;
  }
`;

const Length = styled.span`
  position: absolute;
  right: 3px;
  bottom: 3px;
  padding: 0 4px;
  border-radius: 3px;
  background: rgba(0, 0, 0, 0.7);
  color: white;
  font-size: 11px;
  line-height: 16px;
  font-variant-numeric: tabular-nums;
`;

/** One clip's frame with its length; a plain tile if there is no frame. */
function ClipThumbnail({ clip }: { clip: RecordingClip }) {
  const { data: url } = useRecordingClipThumbnail(clip);
  const label = `Clip ${clip.clip_index}${
    clip.published ? ', already published' : ''
  }`;
  return (
    <Frame $dimmed={clip.published} title={clip.name} aria-label={label}>
      {url && <img src={url} alt="" />}
      <Length>{formatClipDuration(clip.duration)}</Length>
    </Frame>
  );
}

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
            clip={clip}
          />
        ))}
      </Strip>
    </Row>
  );
}
