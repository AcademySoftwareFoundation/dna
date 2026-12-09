import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react';

// Stands in for frontend/packages/app/src/hooks when TranscriptionMenu
// imports it in docs demos (see plugins/dna-app-embed.ts). Only the hooks the
// menu uses, with the same return shapes, driven by timers instead of the
// backend: Start joins a pretend meeting bot, which goes live a moment later;
// pause/resume flips the session's paused flag; Stop ends the session. In
// in-room mode the menu shows its microphone panel instead, backed by a
// pretend recorder.

/** The pretend DNA session the demo's menu belongs to. */
export const DEMO_SESSION_ID = 'demo-session';
/** The in-room demo's session: its own, so two demos on a page pause separately. */
export const DEMO_IN_ROOM_SESSION_ID = 'demo-session-in-room';

export type DemoMeetingMode = 'video_conference' | 'in_room';
export type DemoInRoomStatus = 'idle' | 'starting' | 'recording';
/** The microphone picker's "System default" (DEFAULT_AUDIO_INPUT in the app). */
export const DEMO_DEFAULT_MIC = 'default';
/** Where the app's in-room panel remembers the people count. */
const SPEAKER_COUNT_KEY = 'dna-in-room-speaker-count';
/** Starting... before the pretend recorder is live. */
const IN_ROOM_START_MS = 1200;

/**
 * The menu pauses through the API handler, not a hook, so the fake handler
 * (./api.ts) needs a way into the mounted provider's state: this holds its
 * setter, by session, while a demo is on the page.
 */
const pauseSetters = new Map<string, (paused: boolean) => void>();

/** Pause or resume the demo with that session; a no-op when none is mounted. */
export function setDemoTranscriptionPaused(paused: boolean, sessionId: string): void {
  pauseSetters.get(sessionId)?.(paused);
}

/** The bot statuses the menu shows (BotStatusEnum in @dna/core). */
export type DemoBotStatus = 'idle' | 'joining' | 'transcribing' | 'stopped';

/** Start Transcription's "Connecting..." before the bot is joining. */
const DISPATCH_MS = 700;
/** Joining... before the bot is in the call and transcribing. */
const JOIN_MS = 1800;
/** Stopping... before the bot has left. */
const STOP_MS = 700;

interface TranscriptionDemoState {
  /** null before Start, and again once the menu clears a finished session. */
  status: DemoBotStatus | null;
  paused: boolean;
  isDispatching: boolean;
  isStopping: boolean;
  dispatchBot: (meetingUrl: string) => Promise<void>;
  stopBot: () => Promise<void>;
  clearSession: () => void;
  setPaused: (paused: boolean) => void;
  mode: DemoMeetingMode;
  inRoomStatus: DemoInRoomStatus;
  inRoomStartedAt: number | null;
  startInRoom: () => void;
  stopInRoom: () => void;
  /** The microphone picked in the in-room menu. */
  micId: string;
  setMicId: (id: string) => void;
}

const TranscriptionDemoContext = createContext<TranscriptionDemoState | null>(null);

/** Holds the pretend session; the demo remounts it to start over. */
export function TranscriptionDemoProvider({
  children,
  mode = 'video_conference',
  sessionId = DEMO_SESSION_ID,
}: {
  children: ReactNode;
  mode?: DemoMeetingMode;
  sessionId?: string;
}) {
  const [inRoomStatus, setInRoomStatus] = useState<DemoInRoomStatus>('idle');
  const [inRoomStartedAt, setInRoomStartedAt] = useState<number | null>(null);
  const [micId, setMicId] = useState(DEMO_DEFAULT_MIC);
  const [status, setStatus] = useState<DemoBotStatus | null>(null);
  const [paused, setPaused] = useState(false);
  const [isDispatching, setIsDispatching] = useState(false);
  const [isStopping, setIsStopping] = useState(false);
  const timers = useRef<ReturnType<typeof setTimeout>[]>([]);
  const later = (ms: number, fn: () => void) => {
    timers.current.push(setTimeout(fn, ms));
  };

  useEffect(() => {
    pauseSetters.set(sessionId, setPaused);
    return () => {
      if (pauseSetters.get(sessionId) === setPaused) pauseSetters.delete(sessionId);
    };
  }, [sessionId]);
  useEffect(() => () => timers.current.forEach(clearTimeout), []);

  // Each run starts with the people count on "Not sure", as a first visit to
  // the app would; the panel reads this when the menu opens.
  useState(() => {
    if (mode !== 'in_room') return;
    try {
      localStorage.removeItem(SPEAKER_COUNT_KEY);
    } catch {
      // Storage can be unavailable; the count then simply isn't remembered.
    }
  });

  const startInRoom = useCallback(() => {
    setPaused(false);
    setInRoomStatus('starting');
    later(IN_ROOM_START_MS, () => {
      setInRoomStartedAt(Date.now());
      setInRoomStatus((s) => (s === 'starting' ? 'recording' : s));
    });
  }, []);
  const stopInRoom = useCallback(() => {
    setInRoomStatus('idle');
    setInRoomStartedAt(null);
  }, []);

  const dispatchBot = useCallback(
    (_meetingUrl: string) =>
      new Promise<void>((resolve) => {
        setIsDispatching(true);
        later(DISPATCH_MS, () => {
          setIsDispatching(false);
          setPaused(false);
          setStatus('joining');
          resolve();
          later(JOIN_MS, () => setStatus((s) => (s === 'joining' ? 'transcribing' : s)));
        });
      }),
    [],
  );

  const stopBot = useCallback(
    () =>
      new Promise<void>((resolve) => {
        setIsStopping(true);
        later(STOP_MS, () => {
          setIsStopping(false);
          setStatus('stopped');
          resolve();
        });
      }),
    [],
  );

  const clearSession = useCallback(() => setStatus(null), []);

  const value = useMemo(
    () => ({
      status,
      paused,
      isDispatching,
      isStopping,
      dispatchBot,
      stopBot,
      clearSession,
      setPaused,
      mode,
      inRoomStatus,
      inRoomStartedAt,
      startInRoom,
      stopInRoom,
      micId,
      setMicId,
    }),
    [
      status,
      paused,
      isDispatching,
      isStopping,
      dispatchBot,
      stopBot,
      clearSession,
      mode,
      inRoomStatus,
      inRoomStartedAt,
      startInRoom,
      stopInRoom,
      micId,
    ],
  );
  return (
    <TranscriptionDemoContext.Provider value={value}>{children}</TranscriptionDemoContext.Provider>
  );
}

/** The pretend session, for the demo around the menu (guide and transcript feed). */
export function useTranscriptionDemo(): TranscriptionDemoState {
  const ctx = useContext(TranscriptionDemoContext);
  if (!ctx) throw new Error('useTranscriptionDemo must be used within TranscriptionDemoProvider');
  return ctx;
}

export function useTranscription(_options: {sessionId?: string | null; playlistId: string | null}) {
  const {status, isDispatching, isStopping, dispatchBot, stopBot, clearSession} = useTranscriptionDemo();
  const session = status ? {status} : null;
  return {
    session,
    status: session,
    isDispatching,
    isStopping,
    isLoadingStatus: false,
    error: null as Error | null,
    dispatchBot,
    stopBot,
    clearSession,
  };
}

/** The DNA session the menu reads its paused flag from. */
export function useSession(sessionId: string | null) {
  const {paused} = useTranscriptionDemo();
  return {data: sessionId ? {id: sessionId, transcription_paused: paused} : undefined};
}

export function usePlaylistMetadata(_playlistId: string | null) {
  const {paused} = useTranscriptionDemo();
  return {data: {transcription_paused: paused}};
}

export function useUpsertPlaylistMetadata(_playlistId: string | null) {
  const {setPaused} = useTranscriptionDemo();
  return {
    mutate: (update: {transcription_paused?: boolean}) => {
      if (update.transcription_paused !== undefined) setPaused(update.transcription_paused);
    },
  };
}

/** No browser extension in the docs: the menu shows its meeting-bot panel. */
export function useTranscriptionExtension(_playlistId: string | null) {
  return {
    available: false,
    installState: 'not_installed' as const,
    connection: 'disconnected' as const,
    installUrl: null,
    isActivating: false,
    error: null,
    activate: async () => false,
  };
}

/** The demo's mode: a meeting bot, or the in-room microphone flow. */
export function useMeetingMode() {
  const {mode} = useTranscriptionDemo();
  return {mode, inRoomAvailable: mode === 'in_room'};
}

export function useTranscriptionCapabilities() {
  return {data: {in_room_speaker_detection: true}};
}

/** A pretend recorder: Start goes live a moment later, Stop ends it. */
export function useInRoomTranscription(sessionId: string | null) {
  const {inRoomStatus, inRoomStartedAt, startInRoom, stopInRoom} = useTranscriptionDemo();
  return {
    status: inRoomStatus,
    sessionId: inRoomStatus === 'idle' ? null : sessionId,
    error: null,
    startedAt: inRoomStartedAt,
    silent: false,
    reconnecting: false,
    connectionLost: false,
    isActive: inRoomStatus !== 'idle',
    start: (_deviceId: string | null, _language: string, _maxSpeakers?: number | null) =>
      startInRoom(),
    stop: stopInRoom,
    clearError: () => undefined,
  };
}
