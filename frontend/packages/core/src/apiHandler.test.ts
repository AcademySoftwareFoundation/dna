import { describe, it, expect, vi, beforeEach } from 'vitest';
import axios from 'axios';
import { createApiHandler, User } from './apiHandler';

vi.mock('axios');

const mockedAxios = vi.mocked(axios);

describe('ApiHandler', () => {
  let mockAxiosInstance: {
    get: ReturnType<typeof vi.fn>;
    post: ReturnType<typeof vi.fn>;
    put: ReturnType<typeof vi.fn>;
    patch: ReturnType<typeof vi.fn>;
    delete: ReturnType<typeof vi.fn>;
    interceptors: {
      request: { use: ReturnType<typeof vi.fn> };
    };
  };
  let requestInterceptor: (
    config: Record<string, unknown>
  ) => Record<string, unknown>;

  beforeEach(() => {
    vi.clearAllMocks();

    mockAxiosInstance = {
      get: vi.fn(),
      post: vi.fn(),
      put: vi.fn(),
      patch: vi.fn(),
      delete: vi.fn(),
      interceptors: {
        request: {
          use: vi.fn((interceptor) => {
            requestInterceptor = interceptor;
          }),
        },
      },
    };

    vi.mocked(mockedAxios.create).mockReturnValue(
      mockAxiosInstance as unknown as ReturnType<typeof axios.create>
    );
  });

  describe('createApiHandler', () => {
    it('should create an axios instance with correct config', () => {
      createApiHandler({ baseURL: 'http://localhost:8000' });

      expect(mockedAxios.create).toHaveBeenCalledWith({
        baseURL: 'http://localhost:8000',
        timeout: 30000,
        headers: {
          'Content-Type': 'application/json',
        },
      });
    });

    it('should use custom timeout when provided', () => {
      createApiHandler({ baseURL: 'http://localhost:8000', timeout: 60000 });

      expect(mockedAxios.create).toHaveBeenCalledWith({
        baseURL: 'http://localhost:8000',
        timeout: 60000,
        headers: {
          'Content-Type': 'application/json',
        },
      });
    });

    it('should set up request interceptor', () => {
      createApiHandler({ baseURL: 'http://localhost:8000' });

      expect(mockAxiosInstance.interceptors.request.use).toHaveBeenCalled();
    });
  });

  describe('setUser / getUser', () => {
    it('should store and retrieve user', () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      const user: User = { id: '123', name: 'Test User', token: 'test-token' };

      api.setUser(user);

      expect(api.getUser()).toEqual(user);
    });

    it('should return null when no user is set', () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });

      expect(api.getUser()).toBeNull();
    });

    it('should allow clearing user by setting null', () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      const user: User = { id: '123', token: 'test-token' };

      api.setUser(user);
      api.setUser(null);

      expect(api.getUser()).toBeNull();
    });
  });

  describe('request interceptor', () => {
    it('should add Authorization header when user has token', () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      api.setUser({ id: '123', token: 'my-jwt-token' });

      const config = { headers: {} as Record<string, string> };
      const result = requestInterceptor(config);

      expect(result.headers).toEqual({
        Authorization: 'Bearer my-jwt-token',
        'X-User-Id': '123',
      });
    });

    it('should add X-User-Id header when user is set', () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      api.setUser({ id: 'user-456' });

      const config = { headers: {} as Record<string, string> };
      const result = requestInterceptor(config);

      expect(result.headers).toEqual({
        'X-User-Id': 'user-456',
      });
    });

    it('should not add headers when no user is set', () => {
      createApiHandler({ baseURL: 'http://localhost:8000' });

      const config = { headers: {} as Record<string, string> };
      const result = requestInterceptor(config);

      expect(result.headers).toEqual({});
    });
  });

  describe('get', () => {
    it('should make GET request and return data', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      const mockData = { id: 1, name: 'Test' };
      mockAxiosInstance.get.mockResolvedValue({ data: mockData });

      const result = await api.get<typeof mockData>('/test');

      expect(mockAxiosInstance.get).toHaveBeenCalledWith('/test', undefined);
      expect(result).toEqual(mockData);
    });

    it('should pass config to GET request', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      mockAxiosInstance.get.mockResolvedValue({ data: {} });
      const config = { params: { filter: 'active' } };

      await api.get('/test', config);

      expect(mockAxiosInstance.get).toHaveBeenCalledWith('/test', config);
    });
  });

  describe('post', () => {
    it('should make POST request and return data', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      const mockData = { id: 1, created: true };
      const postData = { name: 'New Item' };
      mockAxiosInstance.post.mockResolvedValue({ data: mockData });

      const result = await api.post<typeof mockData>('/test', postData);

      expect(mockAxiosInstance.post).toHaveBeenCalledWith(
        '/test',
        postData,
        undefined
      );
      expect(result).toEqual(mockData);
    });

    it('should pass config to POST request', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      mockAxiosInstance.post.mockResolvedValue({ data: {} });
      const postData = { name: 'New Item' };
      const config = { headers: { 'X-Custom': 'value' } };

      await api.post('/test', postData, config);

      expect(mockAxiosInstance.post).toHaveBeenCalledWith(
        '/test',
        postData,
        config
      );
    });
  });

  describe('put', () => {
    it('should make PUT request and return data', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      const mockData = { id: 1, updated: true };
      const putData = { name: 'Updated Item' };
      mockAxiosInstance.put.mockResolvedValue({ data: mockData });

      const result = await api.put<typeof mockData>('/test/1', putData);

      expect(mockAxiosInstance.put).toHaveBeenCalledWith(
        '/test/1',
        putData,
        undefined
      );
      expect(result).toEqual(mockData);
    });

    it('should pass config to PUT request', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      mockAxiosInstance.put.mockResolvedValue({ data: {} });
      const putData = { name: 'Updated Item' };
      const config = { headers: { 'X-Custom': 'value' } };

      await api.put('/test/1', putData, config);

      expect(mockAxiosInstance.put).toHaveBeenCalledWith(
        '/test/1',
        putData,
        config
      );
    });
  });

  describe('error handling', () => {
    it('should propagate errors from GET requests', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      const error = new Error('Network error');
      mockAxiosInstance.get.mockRejectedValue(error);

      await expect(api.get('/test')).rejects.toThrow('Network error');
    });

    it('should propagate errors from POST requests', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      const error = new Error('Server error');
      mockAxiosInstance.post.mockRejectedValue(error);

      await expect(api.post('/test', {})).rejects.toThrow('Server error');
    });

    it('should propagate errors from PUT requests', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      const error = new Error('Not found');
      mockAxiosInstance.put.mockRejectedValue(error);

      await expect(api.put('/test/1', {})).rejects.toThrow('Not found');
    });
  });

  describe('getProjectsForUser', () => {
    it('should make GET request to correct endpoint', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      const mockProjects = [
        { id: 1, type: 'Project', name: 'Project One' },
        { id: 2, type: 'Project', name: 'Project Two' },
      ];
      mockAxiosInstance.get.mockResolvedValue({ data: mockProjects });

      const result = await api.getProjectsForUser({
        userEmail: 'test@example.com',
      });

      expect(mockAxiosInstance.get).toHaveBeenCalledWith(
        '/projects/user/test%40example.com',
        undefined
      );
      expect(result).toEqual(mockProjects);
    });

    it('should encode special characters in email', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      mockAxiosInstance.get.mockResolvedValue({ data: [] });

      await api.getProjectsForUser({
        userEmail: 'user+test@example.com',
      });

      expect(mockAxiosInstance.get).toHaveBeenCalledWith(
        '/projects/user/user%2Btest%40example.com',
        undefined
      );
    });

    it('should return empty array when no projects found', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      mockAxiosInstance.get.mockResolvedValue({ data: [] });

      const result = await api.getProjectsForUser({
        userEmail: 'newuser@example.com',
      });

      expect(result).toEqual([]);
    });

    it('should propagate errors', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      const error = new Error('User not found');
      mockAxiosInstance.get.mockRejectedValue(error);

      await expect(
        api.getProjectsForUser({ userEmail: 'unknown@example.com' })
      ).rejects.toThrow('User not found');
    });
  });

  describe('getPlaylistsForProject', () => {
    it('should make GET request to correct endpoint', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      const mockPlaylists = [
        { id: 1, type: 'Playlist', code: 'Dailies Review' },
        { id: 2, type: 'Playlist', code: 'Final Review' },
      ];
      mockAxiosInstance.get.mockResolvedValue({ data: mockPlaylists });

      const result = await api.getPlaylistsForProject({ projectId: '42' });

      expect(mockAxiosInstance.get).toHaveBeenCalledWith(
        '/projects/42/playlists',
        undefined
      );
      expect(result).toEqual(mockPlaylists);
    });

    it('should return empty array when no playlists found', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      mockAxiosInstance.get.mockResolvedValue({ data: [] });

      const result = await api.getPlaylistsForProject({ projectId: '999' });

      expect(result).toEqual([]);
    });

    it('should propagate errors', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      const error = new Error('Project not found');
      mockAxiosInstance.get.mockRejectedValue(error);

      await expect(
        api.getPlaylistsForProject({ projectId: '999' })
      ).rejects.toThrow('Project not found');
    });
  });

  describe('sessions', () => {
    it('lists sessions for a project and maps _id to id', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      mockAxiosInstance.get.mockResolvedValue({
        data: [
          {
            _id: 'sess-1',
            name: 'Morning dailies',
            project_id: '42',
            playlist_ids: ['45'],
          },
        ],
      });

      const result = await api.getSessionsForProject({ projectId: '42' });

      expect(mockAxiosInstance.get).toHaveBeenCalledWith(
        '/projects/42/sessions',
        undefined
      );
      expect(result).toEqual([
        {
          _id: 'sess-1',
          id: 'sess-1',
          name: 'Morning dailies',
          project_id: '42',
          playlist_ids: ['45'],
        },
      ]);
    });

    it('creates a session', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      mockAxiosInstance.post.mockResolvedValue({
        data: {
          _id: 'sess-2',
          name: 'Lighting',
          project_id: '42',
          playlist_ids: [],
        },
      });

      const result = await api.createSession({
        projectId: '42',
        name: 'Lighting',
      });

      expect(mockAxiosInstance.post).toHaveBeenCalledWith(
        '/projects/42/sessions',
        { name: 'Lighting' },
        undefined
      );
      expect(result.id).toBe('sess-2');
      expect(result.playlist_ids).toEqual([]);
    });

    it('gets one session', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      mockAxiosInstance.get.mockResolvedValue({
        data: {
          _id: 'sess-1',
          name: 'Morning dailies',
          project_id: '42',
          playlist_ids: [],
        },
      });

      const result = await api.getSession({ sessionId: 'sess-1' });

      expect(mockAxiosInstance.get).toHaveBeenCalledWith(
        '/sessions/sess-1',
        undefined
      );
      expect(result.id).toBe('sess-1');
    });

    it('derives playlists linked to a session from the session document', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      mockAxiosInstance.get.mockResolvedValue({
        data: {
          _id: 'sess-1',
          project_id: '42',
          playlist_ids: ['45', '46'],
        },
      });

      const result = await api.getSessionPlaylists({ sessionId: 'sess-1' });

      expect(mockAxiosInstance.get).toHaveBeenCalledWith(
        '/sessions/sess-1',
        undefined
      );
      expect(result).toEqual({
        session_id: 'sess-1',
        playlist_ids: ['45', '46'],
      });
    });
  });

  describe('getVersionsForPlaylist', () => {
    it('should make GET request to correct endpoint', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      const mockVersions = [
        { id: 1, type: 'Version', name: 'shot_010_v001' },
        { id: 2, type: 'Version', name: 'shot_020_v002' },
      ];
      mockAxiosInstance.get.mockResolvedValue({ data: mockVersions });

      const result = await api.getVersionsForPlaylist({ playlistId: '42' });

      expect(mockAxiosInstance.get).toHaveBeenCalledWith(
        '/playlists/42/versions',
        undefined
      );
      expect(result).toEqual(mockVersions);
    });

    it('should return empty array when no versions found', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      mockAxiosInstance.get.mockResolvedValue({ data: [] });

      const result = await api.getVersionsForPlaylist({ playlistId: '999' });

      expect(result).toEqual([]);
    });

    it('should propagate errors', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      const error = new Error('Playlist not found');
      mockAxiosInstance.get.mockRejectedValue(error);

      await expect(
        api.getVersionsForPlaylist({ playlistId: '999' })
      ).rejects.toThrow('Playlist not found');
    });
  });

  describe('delete', () => {
    it('should make DELETE request and return data', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      const mockData = { deleted: true };
      mockAxiosInstance.delete.mockResolvedValue({ data: mockData });

      const result = await api.delete<typeof mockData>('/test/1');

      expect(mockAxiosInstance.delete).toHaveBeenCalledWith(
        '/test/1',
        undefined
      );
      expect(result).toEqual(mockData);
    });

    it('should pass config to DELETE request', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      mockAxiosInstance.delete.mockResolvedValue({ data: {} });
      const config = { headers: { 'X-Custom': 'value' } };

      await api.delete('/test/1', config);

      expect(mockAxiosInstance.delete).toHaveBeenCalledWith('/test/1', config);
    });

    it('should propagate errors from DELETE requests', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      const error = new Error('Not found');
      mockAxiosInstance.delete.mockRejectedValue(error);

      await expect(api.delete('/test/1')).rejects.toThrow('Not found');
    });
  });

  describe('getDraftNote', () => {
    it('should make GET request to correct endpoint', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      const mockDraftNote = {
        _id: 'abc123',
        user_email: 'test@example.com',
        playlist_id: '1',
        version_id: '2',
        content: 'Test content',
        subject: 'Test subject',
        to: '',
        cc: '',
        links: [],
        version_status: '',
        updated_at: '2025-01-15T00:00:00Z',
        created_at: '2025-01-15T00:00:00Z',
      };
      mockAxiosInstance.get.mockResolvedValue({ data: mockDraftNote });

      const result = await api.getDraftNote({
        playlistId: '1',
        versionId: '2',
        userEmail: 'test@example.com',
      });

      expect(mockAxiosInstance.get).toHaveBeenCalledWith(
        '/playlists/1/versions/2/draft-notes/test%40example.com',
        undefined
      );
      expect(result).toEqual(mockDraftNote);
    });

    it('should return null when no draft note exists', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      mockAxiosInstance.get.mockResolvedValue({ data: null });

      const result = await api.getDraftNote({
        playlistId: '1',
        versionId: '2',
        userEmail: 'test@example.com',
      });

      expect(result).toBeNull();
    });

    it('should encode special characters in email', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      mockAxiosInstance.get.mockResolvedValue({ data: null });

      await api.getDraftNote({
        playlistId: '1',
        versionId: '2',
        userEmail: 'user+test@example.com',
      });

      expect(mockAxiosInstance.get).toHaveBeenCalledWith(
        '/playlists/1/versions/2/draft-notes/user%2Btest%40example.com',
        undefined
      );
    });
  });

  describe('upsertDraftNote', () => {
    it('should make PUT request to correct endpoint with data', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      const mockDraftNote = {
        _id: 'abc123',
        user_email: 'test@example.com',
        playlist_id: '1',
        version_id: '2',
        content: 'Updated content',
        subject: 'Updated subject',
        to: '',
        cc: '',
        links: [],
        version_status: 'pending',
        updated_at: '2025-01-15T00:00:00Z',
        created_at: '2025-01-15T00:00:00Z',
      };
      mockAxiosInstance.put.mockResolvedValue({ data: mockDraftNote });

      const updateData = {
        content: 'Updated content',
        subject: 'Updated subject',
        version_status: 'pending',
      };

      const result = await api.upsertDraftNote({
        playlistId: '1',
        versionId: '2',
        userEmail: 'test@example.com',
        data: updateData,
      });

      expect(mockAxiosInstance.put).toHaveBeenCalledWith(
        '/playlists/1/versions/2/draft-notes/test%40example.com',
        updateData,
        undefined
      );
      expect(result).toEqual(mockDraftNote);
    });

    it('should encode special characters in email', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      mockAxiosInstance.put.mockResolvedValue({ data: {} });

      await api.upsertDraftNote({
        playlistId: '1',
        versionId: '2',
        userEmail: 'user+test@example.com',
        data: { content: 'test' },
      });

      expect(mockAxiosInstance.put).toHaveBeenCalledWith(
        '/playlists/1/versions/2/draft-notes/user%2Btest%40example.com',
        { content: 'test' },
        undefined
      );
    });

    it('should propagate errors', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      const error = new Error('Server error');
      mockAxiosInstance.put.mockRejectedValue(error);

      await expect(
        api.upsertDraftNote({
          playlistId: '1',
          versionId: '2',
          userEmail: 'test@example.com',
          data: { content: 'test' },
        })
      ).rejects.toThrow('Server error');
    });
  });

  describe('deleteDraftNote', () => {
    it('should make DELETE request to correct endpoint', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      mockAxiosInstance.delete.mockResolvedValue({ data: true });

      const result = await api.deleteDraftNote({
        playlistId: '1',
        versionId: '2',
        userEmail: 'test@example.com',
      });

      expect(mockAxiosInstance.delete).toHaveBeenCalledWith(
        '/playlists/1/versions/2/draft-notes/test%40example.com',
        undefined
      );
      expect(result).toBe(true);
    });

    it('should encode special characters in email', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      mockAxiosInstance.delete.mockResolvedValue({ data: true });

      await api.deleteDraftNote({
        playlistId: '1',
        versionId: '2',
        userEmail: 'user+test@example.com',
      });

      expect(mockAxiosInstance.delete).toHaveBeenCalledWith(
        '/playlists/1/versions/2/draft-notes/user%2Btest%40example.com',
        undefined
      );
    });

    it('should propagate errors', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      const error = new Error('Not found');
      mockAxiosInstance.delete.mockRejectedValue(error);

      await expect(
        api.deleteDraftNote({
          playlistId: '1',
          versionId: '2',
          userEmail: 'test@example.com',
        })
      ).rejects.toThrow('Not found');
    });
  });

  describe('getAllDraftNotes', () => {
    it('should make GET request to correct endpoint', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      const mockDraftNotes = [
        {
          _id: 'abc123',
          user_email: 'user1@example.com',
          playlist_id: '1',
          version_id: '2',
          content: 'Note 1',
          subject: '',
          to: '',
          cc: '',
          links: [],
          version_status: '',
          updated_at: '2025-01-15T00:00:00Z',
          created_at: '2025-01-15T00:00:00Z',
        },
        {
          _id: 'def456',
          user_email: 'user2@example.com',
          playlist_id: '1',
          version_id: '2',
          content: 'Note 2',
          subject: '',
          to: '',
          cc: '',
          links: [],
          version_status: '',
          updated_at: '2025-01-15T00:00:00Z',
          created_at: '2025-01-15T00:00:00Z',
        },
      ];
      mockAxiosInstance.get.mockResolvedValue({ data: mockDraftNotes });

      const result = await api.getAllDraftNotes({
        playlistId: '1',
        versionId: '2',
      });

      expect(mockAxiosInstance.get).toHaveBeenCalledWith(
        '/playlists/1/versions/2/draft-notes',
        undefined
      );
      expect(result).toEqual(mockDraftNotes);
    });

    it('should return empty array when no draft notes exist', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      mockAxiosInstance.get.mockResolvedValue({ data: [] });

      const result = await api.getAllDraftNotes({
        playlistId: '1',
        versionId: '2',
      });

      expect(result).toEqual([]);
    });

    it('should propagate errors', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      const error = new Error('Server error');
      mockAxiosInstance.get.mockRejectedValue(error);

      await expect(
        api.getAllDraftNotes({
          playlistId: '1',
          versionId: '2',
        })
      ).rejects.toThrow('Server error');
    });
  });

  describe('publishTranscript', () => {
    it('posts to the publish-transcript endpoint and returns the response', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      mockAxiosInstance.post.mockResolvedValue({
        data: {
          transcript_entity_id: 9001,
          outcome: 'created',
          skipped_reason: null,
          segments_count: 12,
        },
      });

      const result = await api.publishTranscript({
        playlistId: '42',
        request: { version_id: '101' },
      });

      expect(mockAxiosInstance.post).toHaveBeenCalledWith(
        '/playlists/42/publish-transcript',
        { version_id: '101' },
        undefined
      );
      expect(result.outcome).toBe('created');
      expect(result.transcript_entity_id).toBe(9001);
      expect(result.segments_count).toBe(12);
    });
  });

  describe('recordings', () => {
    const notFound = { response: { status: 404 } };

    it('getRecordingConfig returns the config', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      mockAxiosInstance.get.mockResolvedValue({
        data: { root: '/data/recordings', allow_any_path: false },
      });

      const config = await api.getRecordingConfig();

      expect(mockAxiosInstance.get).toHaveBeenCalledWith(
        '/recording/config',
        undefined
      );
      expect(config).toEqual({
        root: '/data/recordings',
        allow_any_path: false,
      });
    });

    it('getRecordingConfig is null when recording is off', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      mockAxiosInstance.get.mockRejectedValue(notFound);

      expect(await api.getRecordingConfig()).toBeNull();
    });

    it('getRecordingConfig rethrows other failures', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      const failure = { response: { status: 500 } };
      mockAxiosInstance.get.mockRejectedValue(failure);

      await expect(api.getRecordingConfig()).rejects.toBe(failure);
    });

    it('lists are empty when recording is off', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      mockAxiosInstance.get.mockRejectedValue(notFound);

      expect(await api.getPlaylistRecordingClips('45')).toEqual([]);
      expect(await api.getSessionRecordings('s1')).toEqual([]);
      expect(mockAxiosInstance.get).toHaveBeenCalledWith(
        '/playlists/45/recordings',
        undefined
      );
      expect(mockAxiosInstance.get).toHaveBeenCalledWith(
        '/sessions/s1/recordings',
        undefined
      );
    });

    it('getRecordingClipThumbnailUrl fetches the image as a blob', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      const blob = new Blob(['jpeg'], { type: 'image/jpeg' });
      mockAxiosInstance.get.mockResolvedValue({ data: blob });
      const createObjectURL = vi
        .spyOn(URL, 'createObjectURL')
        .mockReturnValue('blob:thumb');

      const url = await api.getRecordingClipThumbnailUrl({
        recording_id: 'rec 1',
        version_id: '6990',
        clip_index: 2,
      });

      expect(mockAxiosInstance.get).toHaveBeenCalledWith(
        '/recordings/rec%201/clips/6990/2/thumbnail',
        { responseType: 'blob' }
      );
      expect(createObjectURL).toHaveBeenCalledWith(blob);
      expect(url).toBe('blob:thumb');
      createObjectURL.mockRestore();
    });

    it('publishRecording posts without a timeout', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      mockAxiosInstance.post.mockResolvedValue({
        data: {
          entity_id: '312',
          outcome: 'published',
          published_count: 2,
          skipped_count: 0,
          clip_version_ids: ['9001', '9002'],
        },
      });

      const result = await api.publishRecording({
        playlistId: '45',
        request: { version_id: '6990' },
      });

      expect(mockAxiosInstance.post).toHaveBeenCalledWith(
        '/playlists/45/publish-recording',
        { version_id: '6990' },
        { timeout: 0 }
      );
      expect(result.published_count).toBe(2);
    });

    it('getSessionRecorder reads the recorder, absent when recording is off', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      mockAxiosInstance.get.mockResolvedValueOnce({
        data: { connected: true, source: 'rv' },
      });
      expect(await api.getSessionRecorder('s 1')).toEqual({
        connected: true,
        source: 'rv',
      });
      expect(mockAxiosInstance.get).toHaveBeenCalledWith(
        '/sessions/s%201/recorder',
        undefined
      );

      mockAxiosInstance.get.mockRejectedValueOnce({
        isAxiosError: true,
        response: { status: 404 },
      });
      expect(await api.getSessionRecorder('s1')).toEqual({ connected: false });
    });

    it('requestRecorder posts the action and waits longer than usual', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      mockAxiosInstance.post.mockResolvedValue({ data: { connected: true } });

      await api.requestRecorder('s1', 'start');
      await api.requestRecorder('s1', 'stop');

      expect(mockAxiosInstance.post).toHaveBeenCalledWith(
        '/sessions/s1/recorder/start',
        undefined,
        { timeout: 60_000 }
      );
      expect(mockAxiosInstance.post).toHaveBeenCalledWith(
        '/sessions/s1/recorder/stop',
        undefined,
        { timeout: 60_000 }
      );
    });

    it('requestRecorder says whose microphone on start and resume only', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      mockAxiosInstance.post.mockResolvedValue({ data: { connected: true } });

      await api.requestRecorder('s1', 'start', 'live');
      await api.requestRecorder('s1', 'resume', 'recorder');
      await api.requestRecorder('s1', 'pause', 'live');

      expect(mockAxiosInstance.post).toHaveBeenCalledWith(
        '/sessions/s1/recorder/start',
        { audio: 'live' },
        { timeout: 60_000 }
      );
      expect(mockAxiosInstance.post).toHaveBeenCalledWith(
        '/sessions/s1/recorder/resume',
        { audio: 'recorder' },
        { timeout: 60_000 }
      );
      expect(mockAxiosInstance.post).toHaveBeenCalledWith(
        '/sessions/s1/recorder/pause',
        undefined,
        { timeout: 60_000 }
      );
    });

    it('retryRecordingCut posts to the segment route', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      mockAxiosInstance.post.mockResolvedValue({ data: { _id: 'rec1' } });

      await api.retryRecordingCut('rec1');

      expect(mockAxiosInstance.post).toHaveBeenCalledWith(
        '/recordings/rec1/segment',
        undefined,
        undefined
      );
    });
  });

  describe('schema and entity update', () => {
    it('getEntitySchema requests the schema for an entity type', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      mockAxiosInstance.get.mockResolvedValue({
        data: [
          {
            code: 'sg_cut_in',
            display_name: 'Cut In',
            data_type: 'number',
            editable: true,
            acceptable_values: null,
            source: 'provider',
          },
        ],
      });

      const fields = await api.getEntitySchema({
        entityType: 'shot',
        projectId: '124',
      });

      expect(mockAxiosInstance.get).toHaveBeenCalledWith(
        '/schema/shot?project_id=124',
        undefined
      );
      expect(fields[0].code).toBe('sg_cut_in');
    });

    it('getEntitySchema requests DNA fields when asked', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      mockAxiosInstance.get.mockResolvedValue({ data: [] });

      await api.getEntitySchema({
        entityType: 'task',
        projectId: '7',
        includeDnaFields: true,
      });
      await api.getEntitySchema({ entityType: 'task', includeDnaFields: true });
      await api.getEntitySchema({ entityType: 'task' });

      expect(mockAxiosInstance.get).toHaveBeenNthCalledWith(
        1,
        '/schema/task?project_id=7&include_dna_fields=true',
        undefined
      );
      expect(mockAxiosInstance.get).toHaveBeenNthCalledWith(
        2,
        '/schema/task?include_dna_fields=true',
        undefined
      );
      expect(mockAxiosInstance.get).toHaveBeenNthCalledWith(
        3,
        '/schema/task',
        undefined
      );
    });

    it('getEntity requests an entity with additional fields', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      mockAxiosInstance.get.mockResolvedValue({
        data: { type: 'Shot', id: '9', additional_fields: { sg_cut_in: 1 } },
      });

      const shot = await api.getEntity({
        entityType: 'Shot',
        entityId: '9',
        additionalFields: ['sg_cut_in', 'sg_cut_out'],
      });
      await api.getEntity({ entityType: 'version', entityId: '3' });

      expect(mockAxiosInstance.get).toHaveBeenNthCalledWith(
        1,
        '/shot/9?additional_fields=sg_cut_in%2Csg_cut_out',
        undefined
      );
      expect(mockAxiosInstance.get).toHaveBeenNthCalledWith(
        2,
        '/version/3',
        undefined
      );
      expect(shot.id).toBe('9');
    });

    it('updateEntity patches DNA fields and additional fields', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      mockAxiosInstance.patch.mockResolvedValue({
        data: {
          type: 'Shot',
          id: '1',
          name: 'sh010',
          additional_fields: { sg_cut_in: 1001 },
        },
      });

      const shot = await api.updateEntity({
        entityType: 'shot',
        entityId: '1',
        fields: { description: 'updated' },
        additionalFields: { sg_cut_in: 1001 },
      });

      expect(mockAxiosInstance.patch).toHaveBeenCalledWith(
        '/entities/shot/1',
        {
          fields: { description: 'updated' },
          additional_fields: { sg_cut_in: 1001 },
        },
        undefined
      );
      expect(shot.id).toBe('1');
    });
  });

  describe('note QC endpoints', () => {
    it('getQCChecks maps id to _id', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      mockAxiosInstance.get.mockResolvedValue({
        data: [
          {
            id: 'oid1',
            user_email: 'u@x.com',
            name: 'N',
            prompt: 'P',
            severity: 'warning',
            enabled: true,
            updated_at: '2025-01-01T00:00:00Z',
            created_at: '2025-01-01T00:00:00Z',
          },
        ],
      });

      const rows = await api.getQCChecks({ userEmail: 'u@x.com' });
      expect(rows[0]._id).toBe('oid1');
      expect(mockAxiosInstance.get).toHaveBeenCalledWith(
        '/users/u%40x.com/qc-checks',
        undefined
      );
    });

    it('runQCChecks posts user_email and returns results', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      mockAxiosInstance.post.mockResolvedValue({
        data: {
          results: [
            {
              check_id: 'c1',
              check_name: 'A',
              severity: 'warning',
              passed: true,
            },
          ],
        },
      });

      const results = await api.runQCChecks({
        playlistId: '1',
        versionId: '2',
        userEmail: 'u@x.com',
      });
      expect(results).toHaveLength(1);
      expect(mockAxiosInstance.post).toHaveBeenCalledWith(
        '/playlists/1/versions/2/run-qc-checks',
        { user_email: 'u@x.com' },
        { timeout: 180_000 }
      );
    });
  });

  describe('getTranscriptionLanguages', () => {
    it('should GET the provider language list', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      const mockResponse = {
        languages: [
          { code: 'en', label: 'English' },
          { code: '', label: 'Auto-detect' },
        ],
        default: 'en',
      };
      mockAxiosInstance.get.mockResolvedValue({ data: mockResponse });

      const result = await api.getTranscriptionLanguages();

      expect(mockAxiosInstance.get).toHaveBeenCalledWith(
        '/transcription/languages',
        undefined
      );
      expect(result).toEqual(mockResponse);
    });
  });

  describe('getTranscriptionCapabilities', () => {
    it('should GET the deployment meeting modes', async () => {
      const api = createApiHandler({ baseURL: 'http://localhost:8000' });
      const mockResponse = {
        meeting_modes: ['video_conference', 'in_room'],
        default_meeting_mode: 'video_conference',
      };
      mockAxiosInstance.get.mockResolvedValue({ data: mockResponse });

      const result = await api.getTranscriptionCapabilities();

      expect(mockAxiosInstance.get).toHaveBeenCalledWith(
        '/transcription/capabilities',
        undefined
      );
      expect(result).toEqual(mockResponse);
    });
  });
});
