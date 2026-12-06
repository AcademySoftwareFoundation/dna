import axios, { AxiosInstance, AxiosRequestConfig, AxiosResponse } from 'axios';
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
  NoteQCCheck,
  NoteQCCheckCreate,
  NoteQCCheckUpdate,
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
  login?: string;
}

export interface AuthPrincipalDto {
  email: string;
  login: string;
  provider: string;
  name?: string | null;
}

export interface AuthSessionDto {
  token: string;
  expires_in?: number | null;
  principal: AuthPrincipalDto;
}

export interface ApiHandlerConfig {
  baseURL: string;
  timeout?: number;
}

export type AuthRefreshHandler = () => Promise<string | null>;
export type ForbiddenHandler = () => void;

/** Required on cookie-authenticated auth calls (CSRF protection). */
const CSRF_HEADERS = { 'X-DNA-CSRF': '1' };

function normalizeNoteQCCheck(raw: NoteQCCheck & { id?: string }): NoteQCCheck {
  return {
    ...raw,
    _id: raw._id || raw.id || '',
  };
}

class ApiHandler {
  private axiosInstance: AxiosInstance;
  private currentUser: User | null = null;
  private refreshHandler: AuthRefreshHandler | null = null;
  private refreshPromise: Promise<string | null> | null = null;
  private refreshAuthPromise: Promise<AuthSessionDto> | null = null;
  private forbiddenHandler: ForbiddenHandler | null = null;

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
      const identity = this.currentUser?.email || this.currentUser?.id;
      if (identity) {
        requestConfig.headers['X-User-Id'] = identity;
      }
      return requestConfig;
    });

    this.axiosInstance.interceptors.response.use(
      (response) => response,
      async (error) => {
        const original = error.config as
          | (AxiosRequestConfig & { _retry?: boolean })
          | undefined;
        if (
          error.response?.status === 401 &&
          original &&
          !original._retry &&
          this.refreshHandler &&
          !String(original.url || '').includes('/auth/')
        ) {
          original._retry = true;
          if (!this.refreshPromise) {
            this.refreshPromise = this.refreshHandler().finally(() => {
              this.refreshPromise = null;
            });
          }
          const token = await this.refreshPromise;
          if (token) {
            original.headers = {
              ...original.headers,
              Authorization: `Bearer ${token}`,
            };
            return this.axiosInstance.request(original);
          }
        }
        if (
          error.response?.status === 403 &&
          this.forbiddenHandler &&
          !String(original?.url || '').includes('/auth/')
        ) {
          this.forbiddenHandler();
        }
        return Promise.reject(error);
      }
    );
  }

  setUser(user: User | null): void {
    this.currentUser = user;
  }

  getUser(): User | null {
    return this.currentUser;
  }

  setAuthRefreshHandler(handler: AuthRefreshHandler | null): void {
    this.refreshHandler = handler;
  }

  /** Called when the backend answers 403 (access denied) to an API call. */
  setForbiddenHandler(handler: ForbiddenHandler | null): void {
    this.forbiddenHandler = handler;
  }

  async login(
    username: string,
    password: string,
    authToken?: string
  ): Promise<AuthSessionDto> {
    return this.post<AuthSessionDto>(
      '/auth/login',
      { username, password, auth_token: authToken },
      { withCredentials: true }
    );
  }

  /**
   * Exchange the refresh cookie for a new access token. Concurrent callers
   * share one request, since refresh tokens are single-use.
   */
  async refreshAuth(): Promise<AuthSessionDto> {
    if (!this.refreshAuthPromise) {
      this.refreshAuthPromise = this.post<AuthSessionDto>(
        '/auth/refresh',
        undefined,
        { withCredentials: true, headers: CSRF_HEADERS }
      ).finally(() => {
        this.refreshAuthPromise = null;
      });
    }
    return this.refreshAuthPromise;
  }

  /** Clear the refresh cookie on the backend. */
  async logout(): Promise<void> {
    await this.post<void>('/auth/logout', undefined, {
      withCredentials: true,
      headers: CSRF_HEADERS,
    });
  }

  async getMe(): Promise<AuthPrincipalDto> {
    return this.get<AuthPrincipalDto>('/auth/me');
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
    return this.post<BotSession>('/transcription/bot', params.request);
  }

  async stopBot(params: StopBotParams): Promise<boolean> {
    return this.delete<boolean>(
      `/transcription/bot/${params.platform}/${encodeURIComponent(params.meetingId)}`
    );
  }

  async getBotStatus(params: GetBotStatusParams): Promise<BotStatus> {
    return this.get<BotStatus>(
      `/transcription/bot/${params.platform}/${encodeURIComponent(params.meetingId)}/status`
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

  /** Languages the configured transcription provider supports, plus its default. */
  async getTranscriptionLanguages(): Promise<TranscriptionLanguagesResponse> {
    return this.get<TranscriptionLanguagesResponse>('/transcription/languages');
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
    return this.get<ProjectGlossary>(
      `/projects/${params.projectId}/glossary`
    );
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

  async uploadAttachment(file: File): Promise<{ id: string; filename: string }> {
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
