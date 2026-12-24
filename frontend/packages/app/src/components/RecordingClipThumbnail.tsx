import styled from 'styled-components';
import { useRecordingClipThumbnail } from '../hooks/useRecordings';
import { formatClipDuration } from './recordingText';

/** A wrapping row of clip thumbnails. */
export const ClipStrip = styled.ul`
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: 0;
  padding: 0;
  list-style: none;
`;

const Item = styled.li`
  width: 112px;
`;

const Caption = styled.span`
  display: block;
  margin-top: 2px;
  overflow: hidden;
  color: ${({ theme }) => theme.colors.text.secondary};
  font-size: 11px;
  line-height: 14px;
  text-overflow: ellipsis;
  white-space: nowrap;
`;

const Frame = styled.div<{ $dimmed: boolean }>`
  position: relative;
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

interface ClipThumbnailProps {
  recordingId: string;
  versionId: string;
  clipIndex: number;
  /** Length of the clip in seconds. */
  duration: number;
  /** The clip's file name, shown on hover. */
  name: string;
  /** Dims the tile and says so to screen readers. */
  published?: boolean;
  /** A line under the tile, e.g. the version the clip shows. */
  caption?: string;
}

/** One clip's frame with its length; a plain tile if there is no frame. */
export function ClipThumbnail({
  recordingId,
  versionId,
  clipIndex,
  duration,
  name,
  published = false,
  caption,
}: ClipThumbnailProps) {
  const { data: url } = useRecordingClipThumbnail({
    recording_id: recordingId,
    version_id: versionId,
    clip_index: clipIndex,
  });
  const label = `Clip ${clipIndex}${published ? ', already published' : ''}`;
  return (
    <Item title={name} aria-label={label}>
      <Frame $dimmed={published}>
        {url && <img src={url} alt="" />}
        <Length>{formatClipDuration(duration)}</Length>
      </Frame>
      {caption && <Caption>{caption}</Caption>}
    </Item>
  );
}
