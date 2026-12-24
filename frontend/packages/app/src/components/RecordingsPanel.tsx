import { Flex, Text } from '@radix-ui/themes';
import { ClipStrip, ClipThumbnail } from './RecordingClipThumbnail';
import { formatClipDuration } from './recordingText';
import { usePlaylistRecordingClips } from '../hooks';

interface RecordingsPanelProps {
  playlistId: string | null;
  versionId: string | null;
}

/**
 * The Recordings tab: the recording clips of the version being looked at,
 * one per time it was in review while a recording was running.
 */
export function RecordingsPanel({
  playlistId,
  versionId,
}: RecordingsPanelProps) {
  const { data, isLoading } = usePlaylistRecordingClips(playlistId);
  const clips =
    data.find((entry) => String(entry.version_id) === String(versionId))
      ?.clips ?? [];

  if (clips.length === 0) {
    return (
      <Text as="p" size="2" color="gray">
        {isLoading
          ? 'Loading recordings...'
          : 'No recordings of this version yet. A clip appears here each ' +
            'time the version is in review while a recording is running.'}
      </Text>
    );
  }

  const total = clips.reduce((sum, clip) => sum + clip.duration, 0);
  const published = clips.filter((clip) => clip.published).length;
  return (
    <Flex direction="column" gap="3">
      <Text size="2" color="gray">
        {clips.length === 1 ? '1 clip' : `${clips.length} clips`},{' '}
        {formatClipDuration(total)}
        {published > 0 &&
          ` · ${published === clips.length ? 'all' : published} published`}
      </Text>
      <ClipStrip aria-label="Recording clips">
        {clips.map((clip) => (
          <ClipThumbnail
            key={`${clip.recording_id}-${clip.clip_index}`}
            recordingId={clip.recording_id}
            versionId={clip.version_id}
            clipIndex={clip.clip_index}
            duration={clip.duration}
            name={clip.name}
            published={clip.published}
            caption={clip.published ? 'Published' : undefined}
          />
        ))}
      </ClipStrip>
    </Flex>
  );
}
