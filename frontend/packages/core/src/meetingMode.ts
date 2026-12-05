/**
 * Meeting mode: how a review is held, which decides where its audio comes
 * from. Mirrors the backend's `dna.models.transcription.MeetingMode`.
 *
 * - `video_conference`: a call transcribed by a meeting bot or the extension.
 * - `in_room`: everyone shares a room and DNA transcribes a microphone.
 */
export type MeetingMode = 'video_conference' | 'in_room';

export const DEFAULT_MEETING_MODE: MeetingMode = 'video_conference';

export const MEETING_MODE_LABELS: Record<MeetingMode, string> = {
  video_conference: 'Video Conference',
  in_room: 'In-Room',
};

/** `GET /transcription/capabilities`. */
export interface TranscriptionCapabilities {
  /** Modes this deployment offers. `video_conference` is always present. */
  meeting_modes: MeetingMode[];
  /** Mode for users who have not chosen one. Always in `meeting_modes`. */
  default_meeting_mode: MeetingMode;
  /**
   * Whether in-room recordings tell speakers apart ("Speaker 1", "Speaker 2").
   * When false, asking how many people are speaking has no effect.
   */
  in_room_speaker_detection?: boolean;
}

export interface ResolvedMeetingMode {
  /** The mode in effect. */
  mode: MeetingMode;
  /** Whether `mode` is the user's saved choice or the deployment default. */
  source: 'user' | 'default';
  /** The deployment default, for labelling the "follow default" option. */
  defaultMode: MeetingMode;
  /** Whether this deployment offers in-room transcription at all. */
  inRoomAvailable: boolean;
}

/**
 * Work out the mode in effect from the user's saved setting ('' or missing
 * means "follow the deployment default") and the deployment's capabilities.
 * A saved mode the deployment no longer offers falls back to the default, and
 * everything resolves to video conference until capabilities have loaded.
 */
export function resolveMeetingMode(
  saved: string | null | undefined,
  capabilities: TranscriptionCapabilities | null | undefined
): ResolvedMeetingMode {
  const available = capabilities?.meeting_modes ?? [DEFAULT_MEETING_MODE];
  const defaultMode = available.includes(
    capabilities?.default_meeting_mode ?? DEFAULT_MEETING_MODE
  )
    ? (capabilities?.default_meeting_mode ?? DEFAULT_MEETING_MODE)
    : DEFAULT_MEETING_MODE;
  const inRoomAvailable = available.includes('in_room');
  const savedMode = available.find((m) => m === saved);
  return savedMode
    ? { mode: savedMode, source: 'user', defaultMode, inRoomAvailable }
    : { mode: defaultMode, source: 'default', defaultMode, inRoomAvailable };
}
