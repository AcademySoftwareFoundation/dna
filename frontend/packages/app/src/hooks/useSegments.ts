import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  StoredSegment,
  type DNAEvent,
  type SegmentUpdatedEventPayload,
  type SpeakersRenamedEventPayload,
  type TranscriptEventPayload,
} from '@dna/core';
import {
  createTranscriptManager,
  type TranscriptManager,
  type TranscriptMessage,
} from '@vexaai/transcript-rendering';
import { apiHandler } from '../api';
import { useEventSubscription } from './useDNAEvents';

export interface UseSegmentsOptions {
  playlistId: string | null;
  versionId: string | null;
  enabled?: boolean;
}

export interface UseSegmentsResult {
  segments: StoredSegment[];
  isLoading: boolean;
  isError: boolean;
  error: Error | null;
  /** Save a correction to a segment's text and/or speaker. */
  editSegment: (
    segmentId: string,
    changes: { text?: string; speaker?: string }
  ) => Promise<void>;
  /** Restore a segment's original text and speaker. */
  revertSegment: (segmentId: string) => Promise<void>;
  /**
   * Rename every segment the transcriber attributed to `original`, across the
   * session and for segments still to come. `name === original` undoes it.
   */
  renameSpeaker: (original: string, name: string) => Promise<void>;
}

/**
 * React hook exposing deduplicated transcript segments for a playlist/version.
 *
 * Single dedup authority: `@vexaai/transcript-rendering`'s `TranscriptManager`.
 *
 * Load order is designed so WS ticks never get wiped by a late REST response
 * and a cached REST response is always merged into the manager before WS
 * ticks start stacking on top:
 *
 * 1. On (playlist, version) change: `manager.clear()`, then seed the manager
 *    from React Query's existing cache for this queryKey (if any) via the
 *    additive tick path.
 * 2. `useQuery` fetches fresh REST; the response is also merged additively
 *    (NOT via `bootstrap()`, which clears state).
 * 3. WS `transcript` events call `manager.handleMessage()` directly.
 *
 * All three paths converge on the same confirmed/pending maps, keyed by
 * Vexa's stable `segment_id`, so duplicates are impossible.
 */
export function useSegments({
  playlistId,
  versionId,
  enabled = true,
}: UseSegmentsOptions): UseSegmentsResult {
  const queryClient = useQueryClient();
  const isEnabled = enabled && playlistId != null && versionId != null;
  const queryKey = useMemo(
    () => ['segments', playlistId, versionId],
    [playlistId, versionId]
  );

  const managerRef = useRef<TranscriptManager<StoredSegment> | null>(null);
  if (managerRef.current === null) {
    managerRef.current = createTranscriptManager<StoredSegment>();
  }

  const activeKeyRef = useRef<string>('');
  const activeKey = `${playlistId ?? '-'}:${versionId ?? '-'}`;

  const [liveSegments, setLiveSegments] = useState<StoredSegment[] | null>(
    null
  );

  // Additive merge: feed confirmed segments into the manager via the tick
  // path (which does not clear state), then pull the reconciled array out.
  const mergeConfirmed = useCallback(
    (rest: StoredSegment[]): StoredSegment[] => {
      const mgr = managerRef.current!;
      if (rest && rest.length > 0) {
        mgr.handleMessage({ type: 'transcript', confirmed: rest, pending: [] });
      }
      return mgr.getSegments();
    },
    []
  );

  // Version change — reset manager, then seed from any cached REST already
  // in React Query so WS ticks append onto the historical transcript rather
  // than replacing it.
  useEffect(() => {
    activeKeyRef.current = activeKey;
    const mgr = managerRef.current!;
    mgr.clear();
    const cached = queryClient.getQueryData<StoredSegment[]>(queryKey);
    if (cached && cached.length > 0) {
      const seeded = mergeConfirmed(cached);
      setLiveSegments(seeded);
    } else {
      setLiveSegments(null);
    }
  }, [activeKey, queryClient, queryKey, mergeConfirmed]);

  const { data, isLoading, isError, error } = useQuery<StoredSegment[], Error>({
    queryKey,
    queryFn: async ({ queryKey: qk }) => {
      const [, qPlaylistId, qVersionId] = qk as [string, string, string];
      const capturedKey = `${qPlaylistId ?? '-'}:${qVersionId ?? '-'}`;
      const rest = await apiHandler.getSegmentsForVersion({
        playlistId: qPlaylistId,
        versionId: qVersionId,
      });
      // If the user switched versions while we were fetching, cache the
      // raw REST under the old queryKey (still valid data for that version)
      // but don't touch the current manager (it's for a different version).
      if (activeKeyRef.current !== capturedKey) {
        return rest;
      }
      const merged = mergeConfirmed(rest);
      setLiveSegments(merged);
      return merged;
    },
    enabled: isEnabled,
    staleTime: 30000,
  });

  const handleTranscript = useCallback(
    (event: DNAEvent<TranscriptEventPayload>) => {
      const payload = event.payload;
      if (playlistId != null && payload.playlist_id !== playlistId) return;
      if (versionId != null && payload.version_id !== versionId) return;
      const message: TranscriptMessage = {
        type: 'transcript',
        speaker: payload.speaker,
        confirmed: (payload.confirmed ?? []) as unknown as StoredSegment[],
        pending: (payload.pending ?? []) as unknown as StoredSegment[],
        ts: payload.ts,
      };
      const next = managerRef.current!.handleMessage(message);
      if (next) {
        setLiveSegments(next);
        queryClient.setQueryData<StoredSegment[]>(queryKey, next);
      }
    },
    [queryClient, queryKey, playlistId, versionId]
  );

  useEventSubscription<TranscriptEventPayload>('transcript', handleTranscript, {
    enabled: isEnabled,
  });

  // Edits and reverts go through the manager like any confirmed segment, so
  // they replace the entry by `segment_id` and survive later transcript ticks.
  const applySegment = useCallback(
    (segment: StoredSegment) => {
      if (
        segment.playlist_id !== playlistId ||
        segment.version_id !== versionId
      ) {
        return;
      }
      const next = mergeConfirmed([segment]);
      setLiveSegments(next);
      queryClient.setQueryData<StoredSegment[]>(queryKey, next);
    },
    [mergeConfirmed, queryClient, queryKey, playlistId, versionId]
  );

  const handleSegmentUpdated = useCallback(
    (event: DNAEvent<SegmentUpdatedEventPayload>) => {
      applySegment(event.payload.segment as unknown as StoredSegment);
    },
    [applySegment]
  );

  useEventSubscription<SegmentUpdatedEventPayload>(
    'segment.updated',
    handleSegmentUpdated,
    { enabled: isEnabled }
  );

  const editSegment = useCallback(
    async (segmentId: string, changes: { text?: string; speaker?: string }) => {
      if (playlistId == null || versionId == null) return;
      applySegment(
        await apiHandler.editSegment({
          playlistId,
          versionId,
          segmentId,
          ...changes,
        })
      );
    },
    [applySegment, playlistId, versionId]
  );

  const revertSegment = useCallback(
    async (segmentId: string) => {
      if (playlistId == null || versionId == null) return;
      applySegment(
        await apiHandler.revertSegment({ playlistId, versionId, segmentId })
      );
    },
    [applySegment, playlistId, versionId]
  );

  // A session-wide rename touches many segments at once, so reload them all.
  // The manager is rebuilt because its live (pending) text is keyed by
  // speaker name and would otherwise linger under the old name.
  const reload = useCallback(async () => {
    if (playlistId == null || versionId == null) return;
    const key = `${playlistId}:${versionId}`;
    const rest = await apiHandler.getSegmentsForVersion({
      playlistId,
      versionId,
    });
    if (activeKeyRef.current !== key) return;
    managerRef.current!.clear();
    const next = mergeConfirmed(rest);
    setLiveSegments(next);
    queryClient.setQueryData<StoredSegment[]>(queryKey, next);
  }, [mergeConfirmed, queryClient, queryKey, playlistId, versionId]);

  const handleSpeakersRenamed = useCallback(
    (event: DNAEvent<SpeakersRenamedEventPayload>) => {
      if (playlistId == null) return;
      if (!event.payload.playlist_ids.includes(playlistId)) return;
      void reload().catch(() => undefined);
    },
    [reload, playlistId]
  );

  useEventSubscription<SpeakersRenamedEventPayload>(
    'speakers.renamed',
    handleSpeakersRenamed,
    { enabled: isEnabled }
  );

  const renameSpeaker = useCallback(
    async (original: string, name: string) => {
      if (playlistId == null) return;
      await apiHandler.renameSpeaker({ playlistId, original, name });
      await reload();
    },
    [reload, playlistId]
  );

  return {
    renameSpeaker,
    editSegment,
    revertSegment,
    segments: liveSegments ?? data ?? [],
    isLoading,
    isError,
    error: error ?? null,
  };
}
