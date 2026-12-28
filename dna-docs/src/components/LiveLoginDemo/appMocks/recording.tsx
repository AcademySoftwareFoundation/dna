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
import {DEMO_SUBMITTER} from './entities';

// Stands in for frontend/packages/app/src/hooks, and hooks/useRecordings,
// when RecordingStatus imports them in docs demos (see
// plugins/dna-app-embed.ts). Only the hooks the Recording menu uses, with the
// same return shapes, driven by timers instead of the backend and RV: a
// pretend RV connects when its menu item is ticked, Start begins a recording
// a moment later, pause ends it and resume begins another, and Stop sends
// the pretend file and cuts it into clips.

/** The pretend DNA session the demo's menu belongs to. */
export const DEMO_RECORDING_SESSION_ID = 'demo-session-recording';

/** What the pretend RV reports it is doing (RecorderPhase in @dna/core). */
export type DemoRecorderPhase = 'idle' | 'recording' | 'uploading';
type DemoAction = 'start' | 'pause' | 'resume' | 'stop';
interface DemoRequest {
  action: DemoAction;
  audio?: 'recorder' | 'live';
}
interface DemoRecording {
  _id: string;
  session_id: string;
  source: string;
  state: 'recording' | 'segmenting' | 'ready';
  t0: string;
  started_by: string;
  segments: {version_id: string; clip_index: number; start: number; end: number; name: string}[];
}

/** This computer's microphone, for a recording that uses it (Local). */
export type DemoLocalMicStatus = 'idle' | 'starting' | 'recording';
/** Starting... before the pretend browser microphone is being transcribed. */
const LOCAL_MIC_START_MS = 900;

/** Start waits on RV's microphone and DNA's transcription. */
const START_MS = 1100;
const PAUSE_MS = 500;
/** The pretend upload, in steps of UPLOAD_STEP percent. */
const UPLOAD_TICK_MS = 160;
const UPLOAD_STEP = 10;
/** Cutting clips... before they are ready. */
const CUT_MS = 1100;
/** How many clips the finished demo recording is cut into. */
const DEMO_CLIPS = 2;

interface RecordingDemoState {
  /** "Let DNA Start and Stop Recording" is ticked in the pretend RV. */
  rvAllowed: boolean;
  setRvAllowed: (allowed: boolean) => void;
  phase: DemoRecorderPhase;
  progress: number | null;
  paused: boolean;
  recordings: DemoRecording[];
  pending: DemoRequest | null;
  request: (request: DemoRequest) => void;
  /** Stop went through and its clips are cut: nothing left to show. */
  finished: boolean;
  /** The pretend microphone of this computer, used when Local is chosen. */
  localMic: DemoLocalMicStatus;
  startLocalMic: () => void;
  stopLocalMic: () => void;
  /** Whose microphone the recording under way uses. */
  audio: 'recorder' | 'live';
}

const RecordingDemoContext = createContext<RecordingDemoState | null>(null);

function clips(count: number) {
  return Array.from({length: count}, (_, index) => ({
    version_id: `demo-${index}`,
    clip_index: 1,
    start: index * 20,
    end: (index + 1) * 20,
    name: `demo_clip${index + 1}`,
  }));
}

/** Holds the pretend RV and its recordings; the demo remounts it to start over. */
export function RecordingDemoProvider({children}: {children: ReactNode}) {
  const [rvAllowed, setAllowed] = useState(false);
  const [phase, setPhase] = useState<DemoRecorderPhase>('idle');
  const [progress, setProgress] = useState<number | null>(null);
  const [paused, setPaused] = useState(false);
  const [recordings, setRecordings] = useState<DemoRecording[]>([]);
  const [pending, setPending] = useState<DemoRequest | null>(null);
  const [finished, setFinished] = useState(false);
  const [localMic, setLocalMic] = useState<DemoLocalMicStatus>('idle');
  const [audio, setAudio] = useState<'recorder' | 'live'>('recorder');
  const timers = useRef<ReturnType<typeof setTimeout>[]>([]);
  const later = (ms: number, fn: () => void) => {
    timers.current.push(setTimeout(fn, ms));
  };
  useEffect(() => () => timers.current.forEach(clearTimeout), []);

  /** The recording under way becomes `state`, with `count` clips. */
  const settle = (state: DemoRecording['state'], count: number) =>
    setRecordings((all) =>
      all.map((recording, index) =>
        index === all.length - 1 ? {...recording, state, segments: clips(count)} : recording,
      ),
    );

  const request = useCallback((asked: DemoRequest) => {
    setPending(asked);
    if (asked.action === 'start' || asked.action === 'resume') {
      setAudio(asked.audio ?? 'recorder');
      later(START_MS, () => {
        setPaused(false);
        setPhase('recording');
        setRecordings((all) => [
          ...all,
          {
            _id: `demo-recording-${all.length}`,
            session_id: DEMO_RECORDING_SESSION_ID,
            source: 'rv',
            state: 'recording',
            t0: new Date().toISOString(),
            started_by: DEMO_SUBMITTER.email ?? '',
            segments: [],
          },
        ]);
        setPending(null);
      });
      return;
    }
    if (asked.action === 'pause') {
      later(PAUSE_MS, () => {
        setPhase('idle');
        setPaused(true);
        settle('ready', 2);
        setPending(null);
      });
      return;
    }
    // Stop: the file is sent, then cut into clips.
    later(PAUSE_MS, () => {
      setPaused(false);
      setPending(null);
      setPhase('uploading');
      setProgress(0);
      settle('segmenting', 0);
      const steps = 100 / UPLOAD_STEP;
      for (let step = 1; step <= steps; step += 1) {
        later(step * UPLOAD_TICK_MS, () => setProgress(step * UPLOAD_STEP));
      }
      later((steps + 1) * UPLOAD_TICK_MS, () => {
        setPhase('idle');
        setProgress(null);
      });
      later((steps + 1) * UPLOAD_TICK_MS + CUT_MS, () => {
        settle('ready', DEMO_CLIPS);
        setFinished(true);
      });
    });
  }, []);

  const startLocalMic = useCallback(() => {
    setLocalMic('starting');
    later(LOCAL_MIC_START_MS, () => setLocalMic((s) => (s === 'starting' ? 'recording' : s)));
  }, []);
  const stopLocalMic = useCallback(() => setLocalMic('idle'), []);

  const setRvAllowed = useCallback((allowed: boolean) => {
    setAllowed(allowed);
    if (!allowed) {
      // Unticking ends a recording under way, as it does in RV.
      setPhase('idle');
      setPaused(false);
      setRecordings((all) =>
        all.map((recording) =>
          recording.state === 'recording'
            ? {...recording, state: 'ready', segments: clips(1)}
            : recording,
        ),
      );
    }
  }, []);

  const value = useMemo(
    () => ({
      rvAllowed,
      setRvAllowed,
      phase,
      progress,
      paused,
      recordings,
      pending,
      request,
      finished,
      localMic,
      startLocalMic,
      stopLocalMic,
      audio,
    }),
    [
      rvAllowed,
      setRvAllowed,
      phase,
      progress,
      paused,
      recordings,
      pending,
      request,
      finished,
      localMic,
      startLocalMic,
      stopLocalMic,
      audio,
    ],
  );
  return <RecordingDemoContext.Provider value={value}>{children}</RecordingDemoContext.Provider>;
}

/** The pretend RV and its recordings, for the demo around the menu. */
export function useRecordingDemoIfAny(): RecordingDemoState | null {
  return useContext(RecordingDemoContext);
}

export function useRecordingDemo(): RecordingDemoState {
  const ctx = useContext(RecordingDemoContext);
  if (!ctx) throw new Error('useRecordingDemo must be used within RecordingDemoProvider');
  return ctx;
}

// ---------- hooks/useRecordings ----------

const CONFIG = {root: '/recordings', allow_any_path: false};

export function useRecordingConfig() {
  return {data: CONFIG};
}

export function useRecordingActive() {
  return true;
}

export function useSessionRecordings(_sessionId: string | null | undefined) {
  return {data: useRecordingDemo().recordings};
}

export function useSessionRecorder(_sessionId: string | null | undefined) {
  const {rvAllowed, phase, progress, paused, audio} = useRecordingDemo();
  const data = useMemo(
    () =>
      rvAllowed
        ? {
            connected: true,
            source: 'rv',
            user: DEMO_SUBMITTER.email,
            phase,
            progress,
            paused,
            microphone:
              phase !== 'recording'
                ? null
                : audio === 'live'
                  ? 'From DNA'
                  : 'Recording and transcribing',
          }
        : {connected: false},
    [rvAllowed, phase, progress, paused, audio],
  );
  return {data};
}

/** The slice of React Query's mutation the menu reads. */
export function useRequestRecorder(_sessionId: string | null | undefined) {
  const {pending, request} = useRecordingDemo();
  // The menu reads `variables` for its "Starting..." wording while pending.
  const last = useRef<DemoRequest>({action: 'start'});
  if (pending) last.current = pending;
  const mutate = useCallback((asked: DemoRequest) => request(asked), [request]);
  const reset = useCallback(() => undefined, []);
  return {
    mutate,
    reset,
    isPending: pending !== null,
    isError: false,
    error: null as Error | null,
    variables: last.current,
  };
}

export function useRetryRecordingCut(_sessionId: string | null | undefined) {
  return {mutate: (_recordingId: string) => undefined, isPending: false, isError: false};
}

// ---------- hooks: this computer's microphone, for the Local choice ----------

export const DEFAULT_AUDIO_INPUT = 'default';

const DEMO_MICROPHONES = [
  {deviceId: 'demo-table-mic', label: 'Table microphone'},
  {deviceId: 'demo-built-in-mic', label: 'Built-in microphone'},
];

export function useAudioInputDevices(_enabled: boolean) {
  const [selectedId, select] = useState(DEFAULT_AUDIO_INPUT);
  return {
    status: 'ready' as const,
    devices: DEMO_MICROPHONES,
    selectedId,
    select,
    requestAccess: async () => undefined,
  };
}

const nothing = () => undefined;

/** A pretend browser microphone: Start is live a moment later, Stop ends it. */
export function useInRoomTranscription(sessionId: string | null) {
  const {localMic, startLocalMic, stopLocalMic} = useRecordingDemo();
  const start = useCallback(
    (_deviceId: string | null, _language: string) => startLocalMic(),
    [startLocalMic],
  );
  return {
    status: localMic,
    sessionId: localMic === 'idle' ? null : sessionId,
    error: null,
    startedAt: null,
    silent: false,
    reconnecting: false,
    connectionLost: false,
    isActive: localMic !== 'idle',
    start,
    stop: stopLocalMic,
    clearError: nothing,
  };
}
