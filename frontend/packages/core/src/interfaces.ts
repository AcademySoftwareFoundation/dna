import type { MeetingMode } from './meetingMode';

export type EntityType =
  | 'Project'
  | 'Shot'
  | 'Asset'
  | 'Note'
  | 'Task'
  | 'Version'
  | 'Playlist';

export interface ProjectReference {
  type: string;
  id: string;
  name?: string;
}

export interface PipelineStep {
  type: string;
  id: string;
  name?: string;
}

export interface UserReference {
  id: string;
  name: string;
  type: string;
}

export interface EntityBase {
  id: string;
  type: EntityType;
  /** Provider fields that are not part of the DNA model, keyed by field code. */
  additional_fields?: Record<string, unknown>;
}

export interface Project extends EntityBase {
  type: 'Project';
  name?: string;
}

export interface Task extends EntityBase {
  type: 'Task';
  name?: string;
  status?: string;
  pipeline_step?: PipelineStep;
  project?: ProjectReference;
  entity?: EntityBase;
}

export interface Note extends EntityBase {
  type: 'Note';
  subject?: string;
  content?: string;
  project?: ProjectReference;
  note_links: EntityBase[];
}

export interface Shot extends EntityBase {
  type: 'Shot';
  name?: string;
  description?: string;
  project?: ProjectReference;
  tasks: Task[];
}

export interface Asset extends EntityBase {
  type: 'Asset';
  name?: string;
  description?: string;
  project?: ProjectReference;
  tasks: Task[];
}

export interface Version extends EntityBase {
  type: 'Version';
  name?: string;
  description?: string;
  status?: string;
  user?: UserReference;
  created_at?: string;
  updated_at?: string;
  movie_path?: string;
  frame_path?: string;
  thumbnail?: string;
  project?: ProjectReference;
  entity?: Shot | Asset;
  task?: Task;
  notes: Note[];
  prodtrack_detail_url?: string;
  prodtrack_entity_detail_url?: string;
}

export interface Playlist extends EntityBase {
  type: 'Playlist';
  code?: string;
  description?: string;
  project?: ProjectReference;
  created_at?: string;
  updated_at?: string;
  versions: Version[];
}

export interface User {
  id: string;
  type: 'User';
  name?: string;
  email?: string;
  login?: string;
}

export type DNAEntity =
  | Project
  | Shot
  | Asset
  | Note
  | Task
  | Version
  | Playlist
  | User;

export interface EntityLink {
  type: string;
  id: string;
}

export interface CreateNoteRequest {
  subject: string;
  content?: string;
  project: ProjectReference;
  note_links?: EntityLink[];
}

export interface GetProjectsForUserParams {
  userEmail: string;
}

export interface GetPlaylistsForProjectParams {
  projectId: string;
}

export interface GetVersionsForPlaylistParams {
  playlistId: string;
}

export interface GetUserByEmailParams {
  userEmail: string;
}

/**
 * Sentinel version_id for a playlist-level "scratch" note: the draft belongs
 * to the playlist itself rather than any version, and publishes as a note
 * linked only to the Playlist entity.
 */
export const SCRATCH_VERSION_ID = '-1';

export interface DraftNoteLink {
  entity_type: string;
  entity_id: string;
  entity_name?: string;
}

export interface DraftNote {
  _id: string;
  user_email: string;
  playlist_id: string;
  version_id: string;
  content: string;
  subject: string;
  to: string;
  cc: string;
  links: DraftNoteLink[];
  version_status: string;
  published: boolean;
  edited: boolean;
  published_note_id?: string | null;
  updated_at: string;
  created_at: string;
  attachment_ids: string[];
}

export interface DraftNoteUpdate {
  content?: string;
  subject?: string;
  to?: string;
  cc?: string;
  links?: DraftNoteLink[];
  version_status?: string;
  edited?: boolean;
  attachment_ids?: string[];
}

export interface GetDraftNoteParams {
  playlistId: string;
  versionId: string;
  userEmail: string;
}

export interface UpsertDraftNoteParams {
  playlistId: string;
  versionId: string;
  userEmail: string;
  data: DraftNoteUpdate;
}

export interface DeleteDraftNoteParams {
  playlistId: string;
  versionId: string;
  userEmail: string;
}

export interface GetAllDraftNotesParams {
  playlistId: string;
  versionId: string;
}

export interface PlaylistMetadata {
  _id: string;
  playlist_id: string;
  has_scratch: boolean;
}

export interface PlaylistMetadataUpdate {
  has_scratch?: boolean;
}

/** DNA-owned review session (source of truth for in-review and transcription). */
export interface Session {
  id: string;
  external_id?: string | null;
  name?: string | null;
  project_id: string;
  playlist_ids: string[];
  in_review_playlist_id?: string | null;
  in_review_version_id?: string | null;
  in_review_pinned?: boolean;
  meeting_id?: string | null;
  platform?: Platform | null;
  vexa_meeting_id?: number | null;
  /** Mode recorded when transcription last started; null until then. */
  meeting_mode?: MeetingMode | null;
  transcription_paused?: boolean;
  transcription_resumed_at?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

/** Convenience shape derived from Session.playlist_ids. */
export interface SessionPlaylists {
  session_id: string;
  playlist_ids: string[];
}

export interface EnsureSessionForPlaylistParams {
  projectId: string;
  playlistId: string;
}

export interface UpdateSessionPlaylistsParams {
  sessionId: string;
  playlistIds: string[];
}

export interface SessionInReviewUpdate {
  in_review_playlist_id?: string | null;
  in_review_version_id?: string | null;
  in_review_pinned?: boolean;
  clear_in_review?: boolean;
}

export interface UpdateSessionInReviewParams {
  sessionId: string;
  data: SessionInReviewUpdate;
}

export interface SessionTranscriptionUpdate {
  transcription_paused?: boolean;
  clear_meeting?: boolean;
  clear_resumed_at?: boolean;
}

export interface UpdateSessionTranscriptionParams {
  sessionId: string;
  data: SessionTranscriptionUpdate;
}

export interface GetSessionsForProjectParams {
  projectId: string;
}

export interface CreateSessionParams {
  projectId: string;
  name: string;
}

export interface GetSessionParams {
  sessionId: string;
}

export interface GetSessionPlaylistsParams {
  sessionId: string;
}

export interface GetPlaylistMetadataParams {
  playlistId: string;
}

export interface UpsertPlaylistMetadataParams {
  playlistId: string;
  data: PlaylistMetadataUpdate;
}

export interface DeletePlaylistMetadataParams {
  playlistId: string;
}

export type Platform = 'google_meet' | 'teams' | 'zoom';

export type BotStatusEnum =
  | 'idle'
  | 'joining'
  | 'waiting_room'
  | 'in_call'
  | 'transcribing'
  | 'failed'
  | 'stopped'
  | 'completed';

export interface DispatchBotRequest {
  platform: Platform;
  meeting_id: string;
  /** Optional; session-scoped dispatch prefers the session's in-review playlist. */
  playlist_id?: string;
  passcode?: string;
  bot_name?: string;
  language?: string;
  meeting_url?: string;
}

export interface BotStatus {
  platform: Platform;
  meeting_id: string;
  status: BotStatusEnum;
  message?: string;
  updated_at: string;
}

export interface BotSession {
  platform: Platform;
  meeting_id: string;
  playlist_id: string;
  status: BotStatusEnum;
  bot_name?: string;
  language?: string;
  created_at: string;
  updated_at: string;
}

export interface TranscriptSegment {
  text: string;
  speaker?: string;
  start_time?: number;
  end_time?: number;
  timestamp: string;
}

export interface Transcript {
  platform: Platform;
  meeting_id: string;
  segments: TranscriptSegment[];
  language?: string;
  duration?: number;
}

/** A language the transcription provider can be asked to transcribe in. */
export interface TranscriptionLanguage {
  /** ISO 639-1 code sent at session start; '' means auto-detect per window. */
  code: string;
  label: string;
}

export interface TranscriptionLanguagesResponse {
  languages: TranscriptionLanguage[];
  /** Code pre-selected for users who haven't chosen a language. */
  default: string;
}

export interface DispatchBotParams {
  sessionId: string;
  request: DispatchBotRequest;
}

export interface StopBotParams {
  sessionId: string;
}

export interface GetBotStatusParams {
  sessionId: string;
}

export interface GetTranscriptParams {
  platform: Platform;
  meetingId: string;
}

export interface StoredSegment {
  id: string;
  segment_id: string;
  playlist_id: string;
  version_id: string;
  text: string;
  speaker?: string;
  language?: string;
  start_time?: number;
  end_time?: number;
  completed?: boolean;
  absolute_start_time: string;
  absolute_end_time: string;
  vexa_updated_at?: string;
  /**
   * The transcriber's text and speaker, present only while the segment
   * carries a user edit (so it can be shown and reverted).
   */
  original?: { text?: string | null; speaker?: string | null } | null;
  /** Set while the segment carries a user edit; null/absent otherwise. */
  edited_at?: string | null;
  edited_by?: string | null;
  /**
   * 'rule': the speaker was set by a session "apply to all" rename rule.
   * 'exempt': a user reverted a rule-renamed segment, so rules skip it.
   */
  speaker_source?: 'rule' | 'exempt' | null;
  created_at: string;
  updated_at: string;
}

export interface GetSegmentsParams {
  playlistId: string;
  versionId: string;
}

export interface EditSegmentParams {
  playlistId: string;
  versionId: string;
  segmentId: string;
  text?: string;
  speaker?: string;
}

export interface RenameSpeakerParams {
  /** Any playlist of the session; the rename covers the whole session. */
  playlistId: string;
  /** The transcriber's speaker attribution to match, e.g. "Speaker 1". */
  original: string;
  /** The name to show instead. Equal to `original` removes the rule. */
  name: string;
}

export interface RenameSpeakerResponse {
  updated: number;
  playlist_ids: string[];
  sessions: number;
}

export interface RevertSegmentParams {
  playlistId: string;
  versionId: string;
  segmentId: string;
}

export interface UserSettings {
  _id: string;
  user_email: string;
  /** Saved custom prompt; empty means use deployment default. */
  note_prompt: string;
  /** Configured default prompt template (for display when note_prompt is empty). */
  default_note_prompt: string;
  preferred_model: string;
  regenerate_on_version_change: boolean;
  regenerate_on_transcript_update: boolean;
  sync_prodtrack_tab_on_version_change: boolean;
  prodtrack_page_type: 'version' | 'entity';
  /** ISO 639-1 code forced on the transcriber; '' means auto-detect. */
  transcription_language: string;
  /** Saved meeting mode; '' means follow the deployment default. */
  meeting_mode: MeetingMode | '';
  /** Folder on the DNA server for this user's recordings; '' is the default. */
  recording_folder?: string;
  updated_at: string;
  created_at: string;
}

export interface UserSettingsUpdate {
  note_prompt?: string;
  preferred_model?: string;
  regenerate_on_version_change?: boolean;
  regenerate_on_transcript_update?: boolean;
  sync_prodtrack_tab_on_version_change?: boolean;
  prodtrack_page_type?: 'version' | 'entity';
  transcription_language?: string;
  meeting_mode?: MeetingMode | '';
  recording_folder?: string;
}

/** Production-specific glossary, keyed by ShotGrid project id. */
export interface ProjectGlossary {
  _id: string;
  project_id: string;
  content: string;
  updated_at: string;
  created_at: string;
}

export interface GetProjectGlossaryParams {
  projectId: string;
}

export interface UpsertProjectGlossaryParams {
  projectId: string;
  content: string;
}

export interface GetUserSettingsParams {
  userEmail: string;
}

export interface UpsertUserSettingsParams {
  userEmail: string;
  data: UserSettingsUpdate;
}

export interface DeleteUserSettingsParams {
  userEmail: string;
}

export interface GenerateNoteParams {
  playlistId: string;
  versionId: string;
  userEmail: string;
  additionalInstructions?: string;
  model?: string;
}

export interface AvailableModelsResponse {
  provider: string;
  models: string[];
  default: string;
}

export interface GenerateNoteResponse {
  suggestion: string;
  prompt: string;
  context: string;
}

export interface AISuggestionGenerationState {
  isLoading: boolean;
  error: Error | null;
}

export type AISuggestionGenerationStateChangeCallback = (
  playlistId: string,
  versionId: string,
  state: AISuggestionGenerationState
) => void;

export type AISuggestionGenerationSuccessCallback = (
  playlistId: string,
  versionId: string,
  response: GenerateNoteResponse
) => void;

// Search types for entity search endpoint
export type SearchableEntityType =
  | 'user'
  | 'shot'
  | 'asset'
  | 'version'
  | 'task'
  | 'playlist';

export interface SearchRequest {
  query: string;
  entity_types: SearchableEntityType[];
  project_id?: string;
  limit?: number;
}

export interface SearchResult {
  type: string;
  id: string;
  name: string;
  description?: string;
  email?: string;
  project?: {
    type: string;
    id: string;
  };
}

export interface SearchResponse {
  results: SearchResult[];
}

export interface SearchEntitiesParams {
  query: string;
  entityTypes: SearchableEntityType[];
  projectId?: string;
  limit?: number;
}

export interface AddVersionToPlaylistParams {
  playlistId: string;
  /** ID of an existing version to add */
  versionId: string;
}

export interface CreatePlaylistParams {
  projectId: string;
  name: string;
}

// Status types for version status dropdown
export interface StatusOption {
  code: string;
  name: string;
}

export interface GetVersionStatusesParams {
  projectId?: string;
}

export interface SchemaFieldOption {
  value: string;
  label: string;
}

export interface SchemaField {
  code: string;
  display_name: string;
  data_type: string;
  editable: boolean;
  acceptable_values?: SchemaFieldOption[] | null;
  /** 'dna' fields are written via `fields`, 'provider' via `additional_fields`. */
  source: 'dna' | 'provider';
}

export interface GetEntitySchemaParams {
  entityType: string;
  projectId?: string;
  includeDnaFields?: boolean;
}

export interface GetEntityParams {
  entityType: string;
  entityId: string;
  additionalFields?: string[];
}

export type EntityFieldLevel = 'version' | 'task' | 'entity';

export interface SelectedEntityField {
  level: EntityFieldLevel;
  code: string;
}

export interface UpdateEntityParams {
  entityType: string;
  entityId: string;
  fields?: Record<string, unknown>;
  additionalFields?: Record<string, unknown>;
}

export interface PublishNoteTarget {
  user_email: string;
  version_id: string;
}

export interface PublishNotesRequest {
  user_email: string;
  targets: PublishNoteTarget[];
  /**
   * If provided, draft version_status changes are applied only for these
   * version ids. Pass [] to suppress status side effects entirely (statuses
   * are then published separately via updateVersionStatus).
   */
  status_version_ids?: string[];
}

export interface PublishNotesResponse {
  published_count: number;
  republished_count: number;
  skipped_count: number;
  failed_count: number;
  total: number;
}

export interface PublishNotesParams {
  playlistId: string;
  request: PublishNotesRequest;
}

export interface UpdateVersionStatusParams {
  versionId: string;
  status: string;
  /**
   * When set, pending version_status values on this playlist's draft notes
   * for the version are cleared server-side after the update.
   */
  playlistId?: string;
}

export interface UpdateVersionStatusResponse {
  success: boolean;
}

export interface PublishTranscriptRequest {
  version_id: string;
}

export interface PublishTranscriptResponse {
  transcript_entity_id: string;
  outcome: 'created' | 'updated' | 'skipped';
  skipped_reason?: string | null;
  segments_count: number;
}

export interface PublishTranscriptParams {
  playlistId: string;
  request: PublishTranscriptRequest;
}

/** A transcript row already pushed to the production tracking system. */
export interface PublishedTranscriptSummary {
  version_id: string;
  meeting_id: string;
  entity_type: string;
  entity_id: string;
  /** Row name in the tracking system, e.g. "transcript-7056-2026-08-12". */
  name: string;
  updated_at: string;
}

/** How this deployment keeps recordings (`GET /recording/config`). */
export interface RecordingConfig {
  /** Folder on the DNA server that recordings are kept under by default. */
  root: string;
  /** Whether a user may choose a location outside `root`. */
  allow_any_path: boolean;
}

export type RecordingState =
  | 'recording'
  | 'awaiting_media'
  | 'segmenting'
  | 'ready'
  | 'failed';

/** One clip cut from a recording: a single visit to a version. */
export interface RecordingSegment {
  playlist_id?: string | null;
  version_id: string;
  clip_index: number;
  start: number;
  end: number;
  name: string;
  published_version_id?: string | null;
  published_entity_id?: string | null;
}

/** One audio/video recording of a review, linked to a DNA session. */
export interface RecordingSession {
  _id: string;
  session_id: string;
  /** What sent the recording, e.g. "rv". */
  source: string;
  state: RecordingState;
  t0: string;
  started_by: string;
  duration?: number | null;
  segments: RecordingSegment[];
  error?: string | null;
}

/** Payload of the `recording.status_changed` event. */
/** Whether a sender, such as RV, is connected that DNA can ask to record. */
export interface RecorderStatus {
  connected: boolean;
  /** Who the recorder is signed in as. */
  user?: string | null;
  /** What the recorder is, e.g. "rv". */
  source?: string | null;
  connected_at?: string | null;
  /** Paused from DNA: the recording was ended, to be resumed as a new one. */
  paused?: boolean;
  /** What the recorder says it is doing. */
  phase?: RecorderPhase | null;
  /** Percent uploaded, while `uploading`. */
  progress?: number | null;
  /** What its microphone is doing, in words to show as they are. */
  microphone?: string | null;
}

export type RecorderPhase =
  | 'idle'
  | 'starting'
  | 'recording'
  | 'saving'
  | 'uploading';

export type RecorderAction = 'start' | 'pause' | 'resume' | 'stop';

/**
 * Whose microphone a recording takes its sound from: the recorder's own
 * (`recorder`, the computer running RV) or the audio DNA is being sent live
 * for the session (`live`, a microphone picked in the web app).
 */
export type RecorderAudio = 'recorder' | 'live';

export interface RecorderChangedEventPayload extends RecorderStatus {
  session_id: string;
}

export interface RecordingStatusEventPayload {
  recording_id: string;
  session_id: string;
  state: RecordingState;
  error?: string | null;
}

/** A recording clip of a version, as listed for the publish dialog. */
export interface RecordingClip {
  recording_id: string;
  /** Reviewed version the clip shows. */
  version_id: string;
  name: string;
  clip_index: number;
  duration: number;
  published: boolean;
  published_version_id?: string | null;
}

export interface VersionRecordingClips {
  version_id: string;
  clips: RecordingClip[];
}

export interface PublishRecordingParams {
  playlistId: string;
  request: { version_id: string };
}

export interface PublishRecordingResponse {
  entity_id: string;
  outcome: 'published' | 'skipped';
  published_count: number;
  skipped_count: number;
  clip_version_ids: string[];
}

export type NoteQCSeverity = 'warning' | 'error';

export interface NoteQCCheck {
  _id: string;
  user_email: string;
  name: string;
  prompt: string;
  severity: NoteQCSeverity;
  enabled: boolean;
  updated_at: string;
  created_at: string;
}

export interface NoteQCCheckCreate {
  name: string;
  prompt: string;
  severity: NoteQCSeverity;
  enabled?: boolean;
}

export interface NoteQCCheckUpdate {
  name?: string;
  prompt?: string;
  severity?: NoteQCSeverity;
  enabled?: boolean;
}

export interface NoteQCAttributeSuggestion {
  to?: string | null;
  cc?: string | null;
  subject?: string | null;
  version_status?: string | null;
  links?: DraftNoteLink[] | null;
}

export interface NoteQCResult {
  check_id: string;
  check_name: string;
  severity: NoteQCSeverity;
  passed: boolean;
  issue?: string | null;
  evidence?: string | null;
  note_suggestion?: string | null;
  attribute_suggestion?: NoteQCAttributeSuggestion | null;
}

export interface RunQCChecksRequestBody {
  user_email: string;
}

export interface RunQCChecksResponseBody {
  results: NoteQCResult[];
}

export interface GetQCChecksParams {
  userEmail: string;
}

export interface CreateQCCheckParams {
  userEmail: string;
  data: NoteQCCheckCreate;
}

export interface UpdateQCCheckParams {
  userEmail: string;
  checkId: string;
  data: NoteQCCheckUpdate;
}

export interface DeleteQCCheckParams {
  userEmail: string;
  checkId: string;
}

export interface RunQCChecksParams {
  playlistId: string;
  versionId: string;
  userEmail: string;
}
