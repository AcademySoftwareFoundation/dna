import { useCallback, useEffect, useSyncExternalStore } from 'react';
import { useAuth } from '../contexts/AuthContext';
import { inRoomRecorder, type InRoomState } from '../inRoom/inRoomRecorder';

const EVENTS_WS_URL = import.meta.env.VITE_WS_URL || 'ws://localhost:8000/ws';

export interface UseInRoomTranscriptionResult extends InRoomState {
  /** True when the recorder is busy with a session (starting or recording). */
  isActive: boolean;
  start: (
    deviceId: string | null,
    language: string,
    maxSpeakers?: number | null
  ) => void;
  stop: () => void;
  /** Dismiss the message left by a recording that ended on its own. */
  clearError: () => void;
}

/**
 * In-room recording state for the given session. The recording itself belongs
 * to the tab-wide `inRoomRecorder`, so it carries on while the component using
 * this hook unmounts and remounts.
 */
export function useInRoomTranscription(
  sessionId: string | null
): UseInRoomTranscriptionResult {
  const state = useSyncExternalStore(
    inRoomRecorder.subscribe,
    inRoomRecorder.getState
  );
  const { token, user } = useAuth();
  // Same substitution the API client makes: without an auth provider the
  // signed-in email stands in for the token.
  const authToken = token === 'noop-token' && user?.email ? user.email : token;

  // Segments are stored against the recording session's in-review version, so
  // moving to a different session must end the recording rather than keep
  // filing this room's speech under the previous one.
  useEffect(() => {
    if (state.sessionId && sessionId && state.sessionId !== sessionId) {
      inRoomRecorder.stop();
    }
  }, [state.sessionId, sessionId]);

  const start = useCallback(
    (
      deviceId: string | null,
      language: string,
      maxSpeakers?: number | null
    ) => {
      if (!sessionId) return;
      void inRoomRecorder.start({
        sessionId,
        deviceId,
        language,
        maxSpeakers: maxSpeakers ?? null,
        eventsWsUrl: EVENTS_WS_URL,
        token: authToken ?? null,
      });
    },
    [sessionId, authToken]
  );

  const stop = useCallback(() => inRoomRecorder.stop(), []);
  const clearError = useCallback(() => inRoomRecorder.clearError(), []);

  return {
    ...state,
    isActive: state.status !== 'idle',
    start,
    stop,
    clearError,
  };
}

/** Subscribe to the live input level (peak, 0 to 1, every 100 ms). */
export function useInRoomLevel(onLevel: (peak: number) => void): void {
  useEffect(() => inRoomRecorder.subscribeLevel(onLevel), [onLevel]);
}
