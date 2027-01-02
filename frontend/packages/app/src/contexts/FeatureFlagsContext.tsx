/* eslint-disable react-refresh/only-export-components */
import {
  createContext,
  useContext,
  useState,
  useCallback,
  type ReactNode,
} from 'react';

const TRANSCRIPTION_KEY = 'dna-transcription-enabled';
const AI_KEY = 'dna-ai-enabled';
const IN_REVIEW_KEY = 'dna-in-review-enabled';
const SESSIONS_KEY = 'dna-sessions-enabled';
const RECORDING_KEY = 'dna-recording-enabled';

function readEnvOverride(envValue: string | undefined): boolean | null {
  if (envValue === 'true') return true;
  if (envValue === 'false') return false;
  return null;
}

const ENV_TRANSCRIPTION = readEnvOverride(
  import.meta.env.VITE_FEATURE_TRANSCRIPTION
);
const ENV_IN_REVIEW = readEnvOverride(import.meta.env.VITE_FEATURE_IN_REVIEW);
const ENV_AI = readEnvOverride(import.meta.env.VITE_FEATURE_AI);
const ENV_SESSIONS = readEnvOverride(import.meta.env.VITE_FEATURE_SESSIONS);
const ENV_RECORDING = readEnvOverride(import.meta.env.VITE_FEATURE_RECORDING);

interface FeatureFlagsContextValue {
  transcriptionEnabled: boolean;
  aiEnabled: boolean;
  inReviewEnabled: boolean;
  sessionsEnabled: boolean;
  /**
   * Whether this user wants recording shown. Only has an effect where the
   * deployment has recording switched on.
   */
  recordingEnabled: boolean;
  recordingLocked: boolean;
  transcriptionLocked: boolean;
  aiLocked: boolean;
  inReviewLocked: boolean;
  sessionsLocked: boolean;
  transcriptionLockReason: string | null;
  inReviewLockReason: string | null;
  sessionsLockReason: string | null;
  setTranscriptionEnabled: (enabled: boolean) => void;
  setAiEnabled: (enabled: boolean) => void;
  setInReviewEnabled: (enabled: boolean) => void;
  setSessionsEnabled: (enabled: boolean) => void;
  setRecordingEnabled: (enabled: boolean) => void;
}

const FeatureFlagsContext = createContext<FeatureFlagsContextValue | null>(
  null
);

export function FeatureFlagsProvider({ children }: { children: ReactNode }) {
  const [transcriptionBase, setTranscriptionState] = useState(() => {
    if (ENV_TRANSCRIPTION !== null) return ENV_TRANSCRIPTION;
    const stored = localStorage.getItem(TRANSCRIPTION_KEY);
    return stored === null ? true : stored === 'true';
  });

  const [aiEnabled, setAiState] = useState(() => {
    if (ENV_AI !== null) return ENV_AI;
    const stored = localStorage.getItem(AI_KEY);
    return stored === null ? true : stored === 'true';
  });

  const [inReviewBase, setInReviewState] = useState(() => {
    if (ENV_IN_REVIEW !== null) return ENV_IN_REVIEW;
    const stored = localStorage.getItem(IN_REVIEW_KEY);
    return stored === null ? true : stored === 'true';
  });

  const [sessionsEnabled, setSessionsState] = useState(() => {
    if (ENV_SESSIONS !== null) return ENV_SESSIONS;
    const stored = localStorage.getItem(SESSIONS_KEY);
    return stored === null ? false : stored === 'true';
  });

  const [recordingEnabled, setRecordingState] = useState(() => {
    if (ENV_RECORDING !== null) return ENV_RECORDING;
    const stored = localStorage.getItem(RECORDING_KEY);
    return stored === null ? true : stored === 'true';
  });

  // Russian-doll dependency: AI ⊆ Transcription ⊆ In Review.
  // AI requires Transcription, and Transcription requires In Review, so
  // enabling a parent (via UI toggle or env override) forces its children on.
  const transcriptionEnabled = transcriptionBase || aiEnabled;
  const inReviewEnabled = inReviewBase || transcriptionEnabled;

  const setTranscriptionEnabled = useCallback((enabled: boolean) => {
    if (ENV_TRANSCRIPTION !== null) return;
    localStorage.setItem(TRANSCRIPTION_KEY, String(enabled));
    setTranscriptionState(enabled);
  }, []);

  const setAiEnabled = useCallback((enabled: boolean) => {
    if (ENV_AI !== null) return;
    localStorage.setItem(AI_KEY, String(enabled));
    setAiState(enabled);
  }, []);

  const setInReviewEnabled = useCallback((enabled: boolean) => {
    if (ENV_IN_REVIEW !== null) return;
    localStorage.setItem(IN_REVIEW_KEY, String(enabled));
    setInReviewState(enabled);
  }, []);

  const setSessionsEnabled = useCallback((enabled: boolean) => {
    if (ENV_SESSIONS !== null) return;
    localStorage.setItem(SESSIONS_KEY, String(enabled));
    setSessionsState(enabled);
  }, []);

  const setRecordingEnabled = useCallback((enabled: boolean) => {
    if (ENV_RECORDING !== null) return;
    localStorage.setItem(RECORDING_KEY, String(enabled));
    setRecordingState(enabled);
  }, []);

  return (
    <FeatureFlagsContext.Provider
      value={{
        transcriptionEnabled,
        aiEnabled,
        inReviewEnabled,
        sessionsEnabled,
        recordingEnabled,
        recordingLocked: ENV_RECORDING !== null,
        transcriptionLocked: ENV_TRANSCRIPTION !== null || aiEnabled,
        aiLocked: ENV_AI !== null,
        inReviewLocked: ENV_IN_REVIEW !== null || transcriptionEnabled,
        sessionsLocked: ENV_SESSIONS !== null,
        transcriptionLockReason:
          ENV_TRANSCRIPTION !== null ? 'pipeline' : aiEnabled ? 'ai' : null,
        inReviewLockReason:
          ENV_IN_REVIEW !== null
            ? 'pipeline'
            : transcriptionEnabled
              ? 'transcription'
              : null,
        sessionsLockReason: ENV_SESSIONS !== null ? 'pipeline' : null,
        setTranscriptionEnabled,
        setAiEnabled,
        setInReviewEnabled,
        setSessionsEnabled,
        setRecordingEnabled,
      }}
    >
      {children}
    </FeatureFlagsContext.Provider>
  );
}

export function useFeatureFlags() {
  const ctx = useContext(FeatureFlagsContext);
  if (!ctx)
    throw new Error('useFeatureFlags must be used within FeatureFlagsProvider');
  return ctx;
}
