import axios, { AxiosInstance, AxiosRequestConfig, AxiosResponse } from 'axios';
import type { TranscriptionCapabilities } from './meetingMode';
import {
  GetProjectsForUserParams,
  GetPlaylistsForProjectParams,
  GetVersionsForPlaylistParams,
  GetUserByEmailParams,
  GetDraftNoteParams,
  GetAllDraftNotesParams,
  UpsertDraftNoteParams,
  DeleteDraftNoteParams,
  GetPlaylistMetadataParams,
  UpsertPlaylistMetadataParams,
  DeletePlaylistMetadataParams,
  DispatchBotParams,
  StopBotParams,
  GetBotStatusParams,
  GetTranscriptParams,
  GetSegmentsParams,
  TranscriptionLanguagesResponse,
  GetUserSettingsParams,
  EditSegmentParams,
  RevertSegmentParams,
  RenameSpeakerParams,
  RenameSpeakerResponse,
  UpsertUserSettingsParams,
  DeleteUserSettingsParams,
  GetProjectGlossaryParams,
  UpsertProjectGlossaryParams,
  ProjectGlossary,
  GenerateNoteParams,
  GenerateNoteResponse,
  AvailableModelsResponse,
  GetVersionStatusesParams,
  GetEntitySchemaParams,
  GetEntityParams,
  SchemaField,
  UpdateEntityParams,
  PublishNotesParams,
  PublishNotesResponse,
  PublishTranscriptParams,
  PublishTranscriptResponse,
  PublishedTranscriptSummary,
  PublishRecordingParams,
  PublishRecordingResponse,
  RecorderAction,
  RecorderAudio,
  RecorderStatus,
  RecordingConfig,
  RecordingSession,
  RecordingClip,
  VersionRecordingClips,
  UpdateVersionStatusParams,
  UpdateVersionStatusResponse,
  DraftNote,
  DNAEntity,
  Playlist,
  PlaylistMetadata,
  Project,
  User as DNAUser,
  Version,
  BotSession,
  BotStatus,
  Transcript,
  StoredSegment,
  UserSettings,
  SearchEntitiesParams,
  SearchResponse,
  SearchResult,
  StatusOption,
  AddVersionToPlaylistParams,
  CreatePlaylistParams,
  CreateSessionParams,
  EnsureSessionForPlaylistParams,
  GetSessionParams,
  GetSessionPlaylistsParams,
  GetSessionsForProjectParams,
  Session,
  SessionPlaylists,
  UpdateSessionInReviewParams,
  UpdateSessionPlaylistsParams,
  UpdateSessionTranscriptionParams,
  NoteQCCheck,
  NoteQCResult,
  RunQCChecksResponseBody,
  GetQCChecksParams,
  CreateQCCheckParams,
  UpdateQCCheckParams,
  DeleteQCCheckParams,
  RunQCChecksParams,
} from './interfaces';

export interface User {
  id: string;
  name?: string;
  email?: string;
  token?: string;
}

export interface ApiHandlerConfig {
  baseURL: string;
  timeout?: number;
}

function normalizeNoteQCCheck(raw: NoteQCCheck & { id?: string }): NoteQCCheck {
  return {
    ...raw,
    _id: raw._id || raw.id || '',
  };
}

/** DNA sessions serialize Mongo `_id`; map to `id` for app code. */
function normalizeSession(raw: Session & { _id?: string }): Session {
  return {
    ...raw,
    id: raw.id || raw._id || '',
    playlist_ids: raw.playlist_ids ?? [],
  };
}

class ApiHandler {
  private axiosInstance: AxiosInstance;
  private currentUser: User | null = null;

  constructor(config: ApiHandlerConfig) {
    this.axiosInstance = axios.create({
      baseURL: config.baseURL,
      timeout: config.timeout ?? 30000,
      headers: {
        'Content-Type': 'application/json',
      },
    });

    this.axiosInstance.interceptors.request.use((requestConfig) => {
      if (this.currentUser?.token) {
        requestConfig.headers.Authorization = `Bearer ${this.currentUser.token}`;
      }
      if (this.currentUser?.id) {
        requestConfig.headers['X-User-Id'] = this.currentUser.id;
      }
      return requestConfig;
    });
  }

  setUser(user: User | null): void {
    this.currentUser = user;
  }

  getUser(): User | null {
    return this.currentUser;
  }

  async get<T>(url: string, config?: AxiosRequestConfig): Promise<T> {
    const response: AxiosResponse<T> = await this.axiosInstance.get(
      url,
      config
    );
    return response.data;
  }

  async post<T>(
    url: string,
    data?: unknown,
    config?: AxiosRequestConfig
  ): Promise<T> {
    const response: AxiosResponse<T> = await this.axiosInstance.post(
      url,
      data,
      config
    );
    return response.data;
  }

  async put<T>(
    url: string,
    data?: unknown,
    config?: AxiosRequestConfig
  ): Promise<T> {
    const response: AxiosResponse<T> = await this.axiosInstance.put(
      url,
      data,
      config
    );
    return response.data;
  }

  async patch<T>(
    url: string,
    data?: unknown,
    config?: AxiosRequestConfig
  ): Promise<T> {
    const response: AxiosResponse<T> = await this.axiosInstance.patch(
      url,
      data,
      config
    );
    return response.data;
  }

  async delete<T>(url: string, config?: AxiosRequestConfig): Promise<T> {
    const response: AxiosResponse<T> = await this.axiosInstance.delete(
      url,
      config
    );
    return response.data;
  }

  async getProjectsForUser(
    params: GetProjectsForUserParams
  ): Promise<Project[]> {
    return this.get<Project[]>(
      `/projects/user/${encodeURIComponent(params.userEmail)}`
    );
  }

  async getPlaylistsForProject(
    params: GetPlaylistsForProjectParams
  ): Promise<Playlist[]> {
    return this.get<Playlist[]>(
      `/projects/${encodeURIComponent(params.projectId)}/playlists`
    );
  }

  async createPlaylist(params: CreatePlaylistParams): Promise<Playlist> {
    return this.post<Playlist>(`/projects/${params.projectId}/playlists`, {
      name: params.name,
    });
  }

  async getSessionsForProject(
    params: GetSessionsForProjectParams
  ): Promise<Session[]> {
    const rows = await this.get<Array<Session & { _id?: string }>>(
      `/projects/${encodeURIComponent(params.projectId)}/sessions`
    );
    return rows.map(normalizeSession);
  }

  async createSession(params: CreateSessionParams): Promise<Session> {
    const row = await this.post<Session & { _id?: string }>(
      `/projects/${encodeURIComponent(params.projectId)}/sessions`,
      { name: params.name }
    );
    return normalizeSession(row);
  }

  async getSession(params: GetSessionParams): Promise<Session> {
    const row = await this.get<Session & { _id?: string }>(
      `/sessions/${encodeURIComponent(params.sessionId)}`
    );
    return normalizeSession(row);
  }

  async getSessionPlaylists(
    params: GetSessionPlaylistsParams
  ): Promise<SessionPlaylists> {
    const session = await this.getSession(params);
    return {
      session_id: session.id,
      playlist_ids: session.playlist_ids ?? [],
    };
  }

  async ensureSessionForPlaylist(
    params: EnsureSessionForPlaylistParams
  ): Promise<Session> {
    const row = await this.post<Session & { _id?: string }>(
      '/sessions/ensure-for-playlist',
      {
        project_id: params.projectId,
        playlist_id: params.playlistId,
      }
    );
    return normalizeSession(row);
  }

  async updateSessionPlaylists(
    params: UpdateSessionPlaylistsParams
  ): Promise<Session> {
    const row = await this.put<Session & { _id?: string }>(
      `/sessions/${encodeURIComponent(params.sessionId)}/playlists`,
      { playlist_ids: params.playlistIds }
    );
    return normalizeSession(row);
  }

  async updateSessionInReview(
    params: UpdateSessionInReviewParams
  ): Promise<Session> {
    const row = await this.put<Session & { _id?: string }>(
      `/sessions/${encodeURIComponent(params.sessionId)}/in-review`,
      params.data
    );
    return normalizeSession(row);
  }

  async updateSessionTranscription(
    params: UpdateSessionTranscriptionParams
  ): Promise<Session> {
    const row = await this.put<Session & { _id?: string }>(
      `/sessions/${encodeURIComponent(params.sessionId)}/transcription`,
      params.data
    );
    return normalizeSession(row);
  }

  async getVersionsForPlaylist(
    params: GetVersionsForPlaylistParams
  ): Promise<Version[]> {
    return this.get<Version[]>(
      `/playlists/${encodeURIComponent(params.playlistId)}/versions`
    );
  }

  async addVersionToPlaylist(
    params: AddVersionToPlaylistParams
  ): Promise<Version> {
    return this.post<Version>(`/playlists/${params.playlistId}/versions`, {
      version_id: params.versionId,
    });
  }

  async getUserByEmail(params: GetUserByEmailParams): Promise<DNAUser> {
    return this.get<DNAUser>(`/users/${encodeURIComponent(params.userEmail)}`);
  }

  async getDraftNote(params: GetDraftNoteParams): Promise<DraftNote | null> {
    return this.get<DraftNote | null>(
      `/playlists/${encodeURIComponent(params.playlistId)}/versions/${encodeURIComponent(params.versionId)}/draft-notes/${encodeURIComponent(params.userEmail)}`
    );
  }

  async upsertDraftNote(params: UpsertDraftNoteParams): Promise<DraftNote> {
    return this.put<DraftNote>(
      `/playlists/${encodeURIComponent(params.playlistId)}/versions/${encodeURIComponent(params.versionId)}/draft-notes/${encodeURIComponent(params.userEmail)}`,
      params.data
    );
  }

  async deleteDraftNote(params: DeleteDraftNoteParams): Promise<boolean> {
    return this.delete<boolean>(
      `/playlists/${encodeURIComponent(params.playlistId)}/versions/${encodeURIComponent(params.versionId)}/draft-notes/${encodeURIComponent(params.userEmail)}`
    );
  }

  async getAllDraftNotes(params: GetAllDraftNotesParams): Promise<DraftNote[]> {
    return this.get<DraftNote[]>(
      `/playlists/${encodeURIComponent(params.playlistId)}/versions/${encodeURIComponent(params.versionId)}/draft-notes`
    );
  }

  async getPlaylistMetadata(
    params: GetPlaylistMetadataParams
  ): Promise<PlaylistMetadata | null> {
    return this.get<PlaylistMetadata | null>(
      `/playlists/${encodeURIComponent(params.playlistId)}/metadata`
    );
  }

  async upsertPlaylistMetadata(
    params: UpsertPlaylistMetadataParams
  ): Promise<PlaylistMetadata> {
    return this.put<PlaylistMetadata>(
      `/playlists/${encodeURIComponent(params.playlistId)}/metadata`,
      params.data
    );
  }

  async deletePlaylistMetadata(
    params: DeletePlaylistMetadataParams
  ): Promise<boolean> {
    return this.delete<boolean>(
      `/playlists/${encodeURIComponent(params.playlistId)}/metadata`
    );
  }

  async dispatchBot(params: DispatchBotParams): Promise<BotSession> {
    return this.post<BotSession>(
      `/sessions/${encodeURIComponent(params.sessionId)}/transcription/bot`,
      params.request
    );
  }

  async stopBot(params: StopBotParams): Promise<boolean> {
    return this.delete<boolean>(
      `/sessions/${encodeURIComponent(params.sessionId)}/transcription/bot`
    );
  }

  async getBotStatus(params: GetBotStatusParams): Promise<BotStatus> {
    return this.get<BotStatus>(
      `/sessions/${encodeURIComponent(params.sessionId)}/transcription/bot/status`
    );
  }

  async getTranscript(params: GetTranscriptParams): Promise<Transcript> {
    return this.get<Transcript>(
      `/transcription/transcript/${params.platform}/${encodeURIComponent(params.meetingId)}`
    );
  }

  async getSegmentsForVersion(
    params: GetSegmentsParams
  ): Promise<StoredSegment[]> {
    return this.get<StoredSegment[]>(
      `/transcription/segments/${encodeURIComponent(params.playlistId)}/${encodeURIComponent(params.versionId)}`
    );
  }

  private segmentPath(p: RevertSegmentParams): string {
    return `/transcription/segments/${encodeURIComponent(p.playlistId)}/${encodeURIComponent(p.versionId)}/${encodeURIComponent(p.segmentId)}`;
  }

  /** Correct a segment's text and/or speaker; the original is kept for revert. */
  async editSegment(params: EditSegmentParams): Promise<StoredSegment> {
    return this.patch<StoredSegment>(this.segmentPath(params), {
      text: params.text,
      speaker: params.speaker,
    });
  }

  /** Discard a user edit and restore the transcriber's text and speaker. */
  async revertSegment(params: RevertSegmentParams): Promise<StoredSegment> {
    return this.post<StoredSegment>(`${this.segmentPath(params)}/revert`);
  }

  /**
   * Rename a speaker on every segment the transcriber attributed to
   * `original`, across the session, including segments still to come.
   */
  async renameSpeaker(
    params: RenameSpeakerParams
  ): Promise<RenameSpeakerResponse> {
    return this.post<RenameSpeakerResponse>(
      `/transcription/speaker-renames/${encodeURIComponent(params.playlistId)}`,
      { original: params.original, name: params.name }
    );
  }

  /** Languages the configured transcription provider supports, plus its default. */
  async getTranscriptionLanguages(): Promise<TranscriptionLanguagesResponse> {
    return this.get<TranscriptionLanguagesResponse>('/transcription/languages');
  }

  /** Meeting modes this deployment offers, plus the default for new users. */
  async getTranscriptionCapabilities(): Promise<TranscriptionCapabilities> {
    return this.get<TranscriptionCapabilities>('/transcription/capabilities');
  }

  async getUserSettings(params: GetUserSettingsParams): Promise<UserSettings> {
    return this.get<UserSettings>(
      `/users/${encodeURIComponent(params.userEmail)}/settings`
    );
  }

  async upsertUserSettings(
    params: UpsertUserSettingsParams
  ): Promise<UserSettings> {
    return this.put<UserSettings>(
      `/users/${encodeURIComponent(params.userEmail)}/settings`,
      params.data
    );
  }

  async deleteUserSettings(params: DeleteUserSettingsParams): Promise<boolean> {
    return this.delete<boolean>(
      `/users/${encodeURIComponent(params.userEmail)}/settings`
    );
  }

  async getProjectGlossary(
    params: GetProjectGlossaryParams
  ): Promise<ProjectGlossary> {
    return this.get<ProjectGlossary>(`/projects/${params.projectId}/glossary`);
  }

  async upsertProjectGlossary(
    params: UpsertProjectGlossaryParams
  ): Promise<ProjectGlossary> {
    return this.put<ProjectGlossary>(`/projects/${params.projectId}/glossary`, {
      content: params.content,
    });
  }

  async generateNote(
    params: GenerateNoteParams
  ): Promise<GenerateNoteResponse> {
    return this.post<GenerateNoteResponse>('/generate-note', {
      playlist_id: params.playlistId,
      version_id: params.versionId,
      user_email: params.userEmail,
      additional_instructions: params.additionalInstructions,
      model: params.model,
    });
  }

  async getAvailableModels(): Promise<AvailableModelsResponse> {
    return this.get<AvailableModelsResponse>('/models');
  }

  async searchEntities(params: SearchEntitiesParams): Promise<SearchResult[]> {
    const response = await this.post<SearchResponse>('/search', {
      query: params.query,
      entity_types: params.entityTypes,
      project_id: params.projectId,
      limit: params.limit ?? 10,
    });
    return response.results;
  }

  async getVersionStatuses(
    params: GetVersionStatusesParams
  ): Promise<StatusOption[]> {
    const queryParams = params.projectId
      ? `?project_id=${encodeURIComponent(params.projectId)}`
      : '';
    return this.get<StatusOption[]>(`/version-statuses${queryParams}`);
  }

  async getEntitySchema(params: GetEntitySchemaParams): Promise<SchemaField[]> {
    const query = new URLSearchParams();
    if (params.projectId) {
      query.set('project_id', params.projectId);
    }
    if (params.includeDnaFields) {
      query.set('include_dna_fields', 'true');
    }
    const queryString = query.toString();
    return this.get<SchemaField[]>(
      `/schema/${encodeURIComponent(params.entityType)}${queryString ? `?${queryString}` : ''}`
    );
  }

  async getEntity(params: GetEntityParams): Promise<DNAEntity> {
    const query = params.additionalFields?.length
      ? `?additional_fields=${encodeURIComponent(params.additionalFields.join(','))}`
      : '';
    return this.get<DNAEntity>(
      `/${encodeURIComponent(params.entityType.toLowerCase())}/${encodeURIComponent(params.entityId)}${query}`
    );
  }

  async updateEntity(params: UpdateEntityParams): Promise<DNAEntity> {
    return this.patch<DNAEntity>(
      `/entities/${encodeURIComponent(params.entityType)}/${encodeURIComponent(params.entityId)}`,
      {
        fields: params.fields ?? {},
        additional_fields: params.additionalFields ?? {},
      }
    );
  }

  async getPlaylistDraftNotes(playlistId: string): Promise<DraftNote[]> {
    return this.get<DraftNote[]>(
      `/playlists/${encodeURIComponent(playlistId)}/draft-notes`
    );
  }

  async publishNotes(
    params: PublishNotesParams
  ): Promise<PublishNotesResponse> {
    return this.post<PublishNotesResponse>(
      `/playlists/${encodeURIComponent(params.playlistId)}/publish-notes`,
      params.request
    );
  }

  async updateVersionStatus(
    params: UpdateVersionStatusParams
  ): Promise<UpdateVersionStatusResponse> {
    return this.patch<UpdateVersionStatusResponse>(
      `/versions/${params.versionId}/status`,
      { status: params.status, playlist_id: params.playlistId ?? null }
    );
  }

  async publishTranscript(
    params: PublishTranscriptParams
  ): Promise<PublishTranscriptResponse> {
    return this.post<PublishTranscriptResponse>(
      `/playlists/${params.playlistId}/publish-transcript`,
      params.request
    );
  }

  async getPublishedTranscripts(
    playlistId: string
  ): Promise<PublishedTranscriptSummary[]> {
    return this.get<PublishedTranscriptSummary[]>(
      `/playlists/${encodeURIComponent(playlistId)}/published-transcripts`
    );
  }

  /**
   * How this deployment keeps recordings, or null when recording is off (the
   * backend answers 404), which is how the app knows not to offer it.
   */
  async getRecordingConfig(): Promise<RecordingConfig | null> {
    return this.getOrNullOn404<RecordingConfig>('/recording/config');
  }

  /** A session's recordings, oldest first; empty when recording is off. */
  async getSessionRecordings(sessionId: string): Promise<RecordingSession[]> {
    const recordings = await this.getOrNullOn404<RecordingSession[]>(
      `/sessions/${encodeURIComponent(sessionId)}/recordings`
    );
    return recordings ?? [];
  }

  /** Recording clips per version of a playlist; empty when recording is off. */
  async getPlaylistRecordingClips(
    playlistId: string
  ): Promise<VersionRecordingClips[]> {
    const clips = await this.getOrNullOn404<VersionRecordingClips[]>(
      `/playlists/${encodeURIComponent(playlistId)}/recordings`
    );
    return clips ?? [];
  }

  /**
   * A clip's thumbnail as an object URL. Fetched rather than linked so the
   * request carries the user's token.
   */
  async getRecordingClipThumbnailUrl(
    clip: Pick<RecordingClip, 'recording_id' | 'version_id' | 'clip_index'>
  ): Promise<string> {
    const response = await this.axiosInstance.get<Blob>(
      `/recordings/${encodeURIComponent(clip.recording_id)}/clips/` +
        `${encodeURIComponent(clip.version_id)}/${clip.clip_index}/thumbnail`,
      { responseType: 'blob' }
    );
    return URL.createObjectURL(response.data);
  }

  /**
   * The sender connected to record a session, if any; not connected when
   * recording is off.
   */
  async getSessionRecorder(sessionId: string): Promise<RecorderStatus> {
    const status = await this.getOrNullOn404<RecorderStatus>(
      `/sessions/${encodeURIComponent(sessionId)}/recorder`
    );
    return status ?? { connected: false };
  }

  /**
   * Ask the session's recorder to start, pause, resume or stop recording.
   * Resolves once it has; rejects with the recorder's reason in
   * `response.data.detail`.
   */
  async requestRecorder(
    sessionId: string,
    action: RecorderAction,
    audio?: RecorderAudio
  ): Promise<RecorderStatus> {
    return this.post<RecorderStatus>(
      `/sessions/${encodeURIComponent(sessionId)}/recorder/${action}`,
      // Only a start (or a resume, which is one) says whose microphone.
      audio && (action === 'start' || action === 'resume')
        ? { audio }
        : undefined,
      // Starting waits on the recorder's microphone and on transcription,
      // which can outlast the default timeout.
      { timeout: 60_000 }
    );
  }

  /** Retry cutting a recording whose cut failed. */
  async retryRecordingCut(recordingId: string): Promise<RecordingSession> {
    return this.post<RecordingSession>(
      `/recordings/${encodeURIComponent(recordingId)}/segment`
    );
  }

  async publishRecording(
    params: PublishRecordingParams
  ): Promise<PublishRecordingResponse> {
    return this.post<PublishRecordingResponse>(
      `/playlists/${encodeURIComponent(params.playlistId)}/publish-recording`,
      params.request,
      // The request lasts as long as the clips take to upload to the
      // tracking system, which can be far longer than the default timeout.
      { timeout: 0 }
    );
  }

  private async getOrNullOn404<T>(url: string): Promise<T | null> {
    try {
      return await this.get<T>(url);
    } catch (error) {
      const status = (error as { response?: { status?: number } } | null)
        ?.response?.status;
      if (status === 404) return null;
      throw error;
    }
  }

  async getQCChecks(params: GetQCChecksParams): Promise<NoteQCCheck[]> {
    const rows = await this.get<(NoteQCCheck & { id?: string })[]>(
      `/users/${encodeURIComponent(params.userEmail)}/qc-checks`
    );
    return rows.map((r) => normalizeNoteQCCheck(r));
  }

  async createQCCheck(params: CreateQCCheckParams): Promise<NoteQCCheck> {
    const row = await this.post<NoteQCCheck & { id?: string }>(
      `/users/${encodeURIComponent(params.userEmail)}/qc-checks`,
      params.data
    );
    return normalizeNoteQCCheck(row);
  }

  async updateQCCheck(params: UpdateQCCheckParams): Promise<NoteQCCheck> {
    const row = await this.put<NoteQCCheck & { id?: string }>(
      `/users/${encodeURIComponent(params.userEmail)}/qc-checks/${encodeURIComponent(params.checkId)}`,
      params.data
    );
    return normalizeNoteQCCheck(row);
  }

  async deleteQCCheck(params: DeleteQCCheckParams): Promise<void> {
    await this.axiosInstance.delete(
      `/users/${encodeURIComponent(params.userEmail)}/qc-checks/${encodeURIComponent(params.checkId)}`
    );
  }

  async runQCChecks(params: RunQCChecksParams): Promise<NoteQCResult[]> {
    const body = await this.post<RunQCChecksResponseBody>(
      `/playlists/${params.playlistId}/versions/${params.versionId}/run-qc-checks`,
      { user_email: params.userEmail },
      { timeout: 180_000 }
    );
    return body.results;
  }

  async uploadAttachment(
    file: File
  ): Promise<{ id: string; filename: string }> {
    const formData = new FormData();
    formData.append('file', file);
    const response = await this.axiosInstance.postForm<{
      id: string;
      filename: string;
    }>('/api/attachments', formData);
    return response.data;
  }

  async deleteAttachment(attachmentId: string): Promise<void> {
    await this.delete(`/api/attachments/${attachmentId}`);
  }

  async getAttachmentBlobUrl(attachmentId: string): Promise<string> {
    const response = await this.axiosInstance.get<Blob>(
      `/api/attachments/${attachmentId}`,
      { responseType: 'blob' }
    );
    return URL.createObjectURL(response.data);
  }
}

export const createApiHandler = (config: ApiHandlerConfig): ApiHandler => {
  return new ApiHandler(config);
};

export { ApiHandler };
