import { useCallback } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type {
  DNAEvent,
  PublishRecordingParams,
  PublishRecordingResponse,
  RecorderAction,
  RecorderAudio,
  RecorderChangedEventPayload,
  RecorderStatus,
  RecordingClip,
  RecordingConfig,
  RecordingSession,
  RecordingStatusEventPayload,
  VersionRecordingClips,
} from '@dna/core';
import { apiHandler } from '../api';
import { useEventSubscription } from './useDNAEvents';
import { useFeatureFlags } from '../contexts';
import { useMeetingMode } from './useMeetingMode';

const NO_CLIPS: VersionRecordingClips[] = [];
const NO_RECORDINGS: RecordingSession[] = [];
const NO_RECORDER: RecorderStatus = { connected: false };

/**
 * How this deployment keeps recordings. `data` is null when recording is
 * off, which is how components decide whether to show anything about it.
 * Fixed for the life of the backend.
 */
export function useRecordingConfig() {
  return useQuery<RecordingConfig | null>({
    queryKey: ['recordingConfig'],
    queryFn: () => apiHandler.getRecordingConfig(),
    staleTime: Infinity,
    retry: false,
  });
}

/**
 * Whether recording is on for this user: they have the feature switched on
 * and their meeting type is In-Room, the one kind of meeting that can be
 * recorded so far. The deployment must offer it too: see useRecordingConfig.
 */
export function useRecordingActive(): boolean {
  const { recordingEnabled } = useFeatureFlags();
  const { mode } = useMeetingMode();
  return recordingEnabled && mode === 'in_room';
}

/** Recording clips of each version on a playlist that has any. */
export function usePlaylistRecordingClips(playlistId: string | null) {
  const recordingEnabled = useRecordingActive();
  const enabled = playlistId != null && recordingEnabled;
  const { data = NO_CLIPS, ...rest } = useQuery<VersionRecordingClips[]>({
    queryKey: ['playlistRecordingClips', playlistId],
    queryFn: () => apiHandler.getPlaylistRecordingClips(playlistId!),
    enabled,
    retry: false,
  });
  // Not the cached list: turning recording off hides clips at once.
  return { data: enabled ? data : NO_CLIPS, ...rest };
}

/**
 * Object URL of a clip's thumbnail; undefined while loading or if there is
 * none. Kept for the life of the page: a clip's frame never changes.
 */
export function useRecordingClipThumbnail(
  clip: Pick<RecordingClip, 'recording_id' | 'version_id' | 'clip_index'>
) {
  return useQuery<string>({
    queryKey: [
      'recordingClipThumbnail',
      clip.recording_id,
      clip.version_id,
      clip.clip_index,
    ],
    queryFn: () => apiHandler.getRecordingClipThumbnailUrl(clip),
    staleTime: Infinity,
    gcTime: Infinity,
    retry: false,
  });
}

export function usePublishRecording() {
  const queryClient = useQueryClient();
  return useMutation<PublishRecordingResponse, Error, PublishRecordingParams>({
    mutationFn: (params) => apiHandler.publishRecording(params),
    // Also after a failure: some clips may have gone through before it.
    onSettled: (_data, _error, variables) => {
      void queryClient.invalidateQueries({
        queryKey: ['playlistRecordingClips', variables.playlistId],
      });
    },
  });
}

/**
 * A session's recordings, kept current by `recording.status_changed`. Empty
 * when there is no session or recording is off.
 */
export function useSessionRecordings(sessionId: string | null | undefined) {
  const queryClient = useQueryClient();
  const { data: config } = useRecordingConfig();
  const recordingEnabled = useRecordingActive();
  const enabled = Boolean(sessionId) && config != null && recordingEnabled;

  const { data = NO_RECORDINGS, ...rest } = useQuery<RecordingSession[]>({
    queryKey: ['sessionRecordings', sessionId],
    queryFn: () => apiHandler.getSessionRecordings(sessionId!),
    enabled,
    retry: false,
  });

  const onStatus = useCallback(
    (event: DNAEvent<RecordingStatusEventPayload>) => {
      if (event.payload.session_id !== sessionId) return;
      void queryClient.invalidateQueries({
        queryKey: ['sessionRecordings', sessionId],
      });
      // New clips become publishable when a recording turns ready.
      void queryClient.invalidateQueries({
        queryKey: ['playlistRecordingClips'],
      });
    },
    [queryClient, sessionId]
  );
  useEventSubscription<RecordingStatusEventPayload>(
    'recording.status_changed',
    onStatus,
    { enabled }
  );

  return { data: enabled ? data : NO_RECORDINGS, ...rest };
}

/**
 * The sender connected to record a session (RV, say), kept current by
 * `recording.recorder_changed`. Not connected when there is no session or
 * recording is off.
 */
export function useSessionRecorder(sessionId: string | null | undefined) {
  const queryClient = useQueryClient();
  const { data: config } = useRecordingConfig();
  const recordingEnabled = useRecordingActive();
  const enabled = Boolean(sessionId) && config != null && recordingEnabled;

  const { data = NO_RECORDER, ...rest } = useQuery<RecorderStatus>({
    queryKey: ['sessionRecorder', sessionId],
    queryFn: () => apiHandler.getSessionRecorder(sessionId!),
    enabled,
    retry: false,
  });

  const onChanged = useCallback(
    (event: DNAEvent<RecorderChangedEventPayload>) => {
      const { session_id, ...status } = event.payload;
      if (session_id !== sessionId) return;
      queryClient.setQueryData<RecorderStatus>(
        ['sessionRecorder', sessionId],
        status
      );
    },
    [queryClient, sessionId]
  );
  useEventSubscription<RecorderChangedEventPayload>(
    'recording.recorder_changed',
    onChanged,
    { enabled }
  );

  return { data: enabled ? data : NO_RECORDER, ...rest };
}

/** Ask the session's recorder to start, pause, resume or stop recording. */
/** What to ask of the recorder; `audio` is whose microphone a start uses. */
export interface RecorderRequest {
  action: RecorderAction;
  audio?: RecorderAudio;
}

export function useRequestRecorder(sessionId: string | null | undefined) {
  const queryClient = useQueryClient();
  return useMutation<RecorderStatus, Error, RecorderRequest>({
    mutationFn: ({ action, audio }) =>
      audio
        ? apiHandler.requestRecorder(sessionId!, action, audio)
        : apiHandler.requestRecorder(sessionId!, action),
    onSettled: () => {
      // The recorder may have gone, which is one way a request fails.
      void queryClient.invalidateQueries({
        queryKey: ['sessionRecorder', sessionId],
      });
      void queryClient.invalidateQueries({
        queryKey: ['sessionRecordings', sessionId],
      });
    },
  });
}

export function useRetryRecordingCut(sessionId: string | null | undefined) {
  const queryClient = useQueryClient();
  return useMutation<RecordingSession, Error, string>({
    mutationFn: (recordingId) => apiHandler.retryRecordingCut(recordingId),
    onSettled: () => {
      void queryClient.invalidateQueries({
        queryKey: ['sessionRecordings', sessionId],
      });
    },
  });
}
