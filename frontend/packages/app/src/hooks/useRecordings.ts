import { useCallback } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type {
  DNAEvent,
  PublishRecordingParams,
  PublishRecordingResponse,
  RecordingClip,
  RecordingConfig,
  RecordingSession,
  RecordingStatusEventPayload,
  VersionRecordingClips,
} from '@dna/core';
import { apiHandler } from '../api';
import { useEventSubscription } from './useDNAEvents';
import { useFeatureFlags } from '../contexts';

const NO_CLIPS: VersionRecordingClips[] = [];
const NO_RECORDINGS: RecordingSession[] = [];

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

/** Recording clips of each version on a playlist that has any. */
export function usePlaylistRecordingClips(playlistId: string | null) {
  const { recordingEnabled } = useFeatureFlags();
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
  const { recordingEnabled } = useFeatureFlags();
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
