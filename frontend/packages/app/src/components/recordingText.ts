import type { RecordingClip, RecordingSession } from '@dna/core';

/** Total length as m:ss, or h:mm:ss from an hour up. */
export function formatClipDuration(totalSeconds: number): string {
  const seconds = Math.max(0, Math.round(totalSeconds));
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = String(seconds % 60).padStart(2, '0');
  return h > 0 ? `${h}:${String(m).padStart(2, '0')}:${s}` : `${m}:${s}`;
}

/** Clips of a version that have not been published yet. */
export function unpublishedClips(clips: RecordingClip[]): RecordingClip[] {
  return clips.filter((clip) => !clip.published);
}

interface Described {
  label: string;
  detail: string;
  color: string;
  pulse: boolean;
}

/** What to say about a recording, for people rather than state machines. */
export function describeRecording(recording: RecordingSession): Described {
  const from = recording.source ? ` from ${recording.source}` : '';
  switch (recording.state) {
    case 'recording':
      return {
        label: 'Recording',
        detail: `Audio and video are being recorded${from}.`,
        color: 'var(--red-9)',
        pulse: true,
      };
    case 'awaiting_media':
      return {
        label: 'Recording stopped',
        detail: `Waiting for the recording to finish uploading${from}.`,
        color: 'var(--amber-9)',
        pulse: true,
      };
    case 'segmenting':
      return {
        label: 'Cutting clips',
        detail: 'The recording is being cut into one clip per version.',
        color: 'var(--amber-9)',
        pulse: true,
      };
    case 'failed':
      return {
        label: 'Recording failed',
        detail: recording.error || 'The recording could not be processed.',
        color: 'var(--red-9)',
        pulse: false,
      };
    case 'ready': {
      const count = recording.segments.length;
      return {
        label: count === 1 ? '1 clip ready' : `${count} clips ready`,
        detail:
          count === 0
            ? 'The recording had no version in review, so no clips were cut.'
            : 'Recording clips are ready to publish.',
        color: 'var(--green-9)',
        pulse: false,
      };
    }
  }
}

/** The reviewed version's name, taken from the front of a clip's name. */
export function clipVersionName(clipName: string): string {
  return clipName.split('_recording_')[0];
}
