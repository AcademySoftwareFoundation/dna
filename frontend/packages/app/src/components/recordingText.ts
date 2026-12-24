import type {
  RecorderStatus,
  RecordingClip,
  RecordingSession,
} from '@dna/core';

/** Name of what is connected to record, for people. */
export function recorderName(recorder: RecorderStatus): string {
  if (recorder.source === 'rv') return 'RV';
  return recorder.source || 'The review player';
}

/** Why a request to the recorder failed, in the server's words if it gave any. */
export function describeRecorderError(reason: unknown): string {
  const detail = (reason as { response?: { data?: { detail?: unknown } } })
    ?.response?.data?.detail;
  if (typeof detail === 'string' && detail) return detail;
  return 'DNA could not reach the recorder. Try again.';
}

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
            : "They are on each version's Recordings tab, ready to publish.",
        color: 'var(--green-9)',
        pulse: false,
      };
    }
  }
}

export type RecorderMode =
  | 'unavailable'
  | 'idle'
  | 'starting'
  | 'recording'
  | 'paused';

export interface PanelStatus extends Described {
  /** Which controls to offer. */
  mode: RecorderMode;
  /** Work is under way that the user is waiting on. */
  busy: boolean;
}

const NO_RECORDING: Described = {
  label: 'Not recording',
  detail: 'Nothing has been recorded in this session yet.',
  color: 'var(--gray-8)',
  pulse: false,
};

/**
 * What the Recording panel says and offers, from the session's latest
 * recording and what the connected recorder (RV, say) reports it is doing.
 * The recorder knows first: it is starting before DNA has a recording, and
 * still uploading after DNA has marked the recording stopped.
 */
export function describePanel(
  latest: RecordingSession | undefined,
  recorder: RecorderStatus
): PanelStatus {
  const connected = recorder.connected;
  const phase = connected ? recorder.phase : null;
  const recording = phase === 'recording' || latest?.state === 'recording';
  if (phase === 'starting') {
    return {
      label: 'Starting...',
      detail: 'Checking the microphone and live transcription.',
      color: 'var(--amber-9)',
      pulse: true,
      mode: 'starting',
      busy: true,
    };
  }
  if (recording && latest?.state !== 'failed') {
    return {
      label: 'Recording',
      detail: 'Picture, sound and a live transcript are being recorded.',
      color: 'var(--red-9)',
      pulse: true,
      mode: connected ? 'recording' : 'unavailable',
      busy: false,
    };
  }
  if (connected && recorder.paused) {
    return {
      label: 'Paused',
      detail:
        'Nothing is being recorded. Resume starts a new recording; what ' +
        'was recorded before the pause is kept.',
      color: 'var(--amber-9)',
      pulse: false,
      mode: 'paused',
      busy: false,
    };
  }
  const mode: RecorderMode = connected ? 'idle' : 'unavailable';
  if (phase === 'saving' || phase === 'uploading') {
    const percent =
      phase === 'uploading' && recorder.progress != null
        ? ` ${recorder.progress}%`
        : '';
    return {
      label: `Sending the recording to DNA${percent}`,
      detail: 'Its clips will be cut once it has arrived.',
      color: 'var(--amber-9)',
      pulse: true,
      mode,
      busy: true,
    };
  }
  const described = latest ? describeRecording(latest) : NO_RECORDING;
  return {
    ...described,
    mode,
    busy: latest?.state === 'awaiting_media' || latest?.state === 'segmenting',
  };
}

/** Elapsed time as m:ss, or h:mm:ss from an hour up. */
export function formatElapsed(ms: number): string {
  return formatClipDuration(Math.floor(Math.max(0, ms) / 1000));
}
