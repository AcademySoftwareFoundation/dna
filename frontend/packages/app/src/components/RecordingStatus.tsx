import {
  useEffect,
  useRef,
  useState,
  type ComponentPropsWithoutRef,
  type ComponentType,
} from 'react';
import styled from 'styled-components';
import {
  AlertCircle,
  Circle,
  Loader2,
  Mic,
  Pause,
  Play,
  Square,
  Video,
} from 'lucide-react';
import { Button, Flex, Popover, Select, Text } from '@radix-ui/themes';
import { useQuery } from '@tanstack/react-query';
import {
  DEFAULT_TRANSCRIPTION_LANGUAGE,
  type RecorderAction,
  type RecordingSession,
  type UserSettings,
} from '@dna/core';
import { apiHandler } from '../api';
import { useAuth } from '../contexts/AuthContext';
import {
  describePanel,
  describeRecorderError,
  formatElapsed,
  recorderName,
} from './recordingText';
import {
  DEFAULT_AUDIO_INPUT,
  useAudioInputDevices,
  useInRoomTranscription,
  useRequestRecorder,
  useRetryRecordingCut,
  useSessionRecorder,
  useSessionRecordings,
} from '../hooks';
import { useRecordingActive, useRecordingConfig } from '../hooks/useRecordings';
import { SplitButton } from './SplitButton';
import { LevelMeter } from './InRoomTranscriptionPanel';

// @radix-ui/themes omits asChild from Popover.Trigger's types even though
// the underlying primitive supports it.
const PopoverTrigger = Popover.Trigger as ComponentType<
  ComponentPropsWithoutRef<typeof Popover.Trigger> & { asChild?: boolean }
>;

const Dot = styled.span<{ $color: string; $pulse: boolean }>`
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex-shrink: 0;
  background: ${({ $color }) => $color};
  animation: ${({ $pulse }) =>
    $pulse ? 'dna-recording-pulse 1.4s ease-in-out infinite' : 'none'};

  @keyframes dna-recording-pulse {
    50% {
      opacity: 0.35;
    }
  }
`;

// Matches the Transcription button, whose place it takes.
const TriggerButton = styled.button`
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 0 14px;
  height: 32px;
  font-size: 13px;
  font-weight: 500;
  font-family: ${({ theme }) => theme.fonts.sans};
  color: ${({ theme }) => theme.colors.text.secondary};
  background: transparent;
  border: 1px solid ${({ theme }) => theme.colors.border.default};
  border-radius: ${({ theme }) => theme.radii.md};
  cursor: pointer;
  transition: all ${({ theme }) => theme.transitions.fast};
  white-space: nowrap;

  &:hover {
    background: ${({ theme }) => theme.colors.bg.surfaceHover};
    border-color: ${({ theme }) => theme.colors.border.strong};
  }
`;

// Matches the square buttons of the collapsed sidebar.
const CollapsedTriggerButton = styled.button`
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  width: 56px;
  height: 56px;
  gap: 8px;
  border: none;
  border-radius: ${({ theme }) => theme.radii.lg};
  background: transparent;
  color: ${({ theme }) => theme.colors.text.muted};
  font-family: ${({ theme }) => theme.fonts.sans};
  font-size: 10px;
  font-weight: 500;
  cursor: pointer;
  transition: all ${({ theme }) => theme.transitions.fast};

  &:hover {
    color: ${({ theme }) => theme.colors.text.primary};
  }
`;

// The panel is laid out like the in-room transcription panel it sits beside.
const Panel = styled.div`
  display: flex;
  flex-direction: column;
  gap: 8px;
  width: 300px;
  max-width: 80vw;
`;

const FieldLabel = styled.label`
  font-size: 12px;
  font-weight: 500;
  color: ${({ theme }) => theme.colors.text.secondary};
`;

const StatusLine = styled.div`
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 13px;
  color: ${({ theme }) => theme.colors.text.secondary};
  font-variant-numeric: tabular-nums;
`;

const Notice = styled.div<{ $tone?: 'error' | 'warning' }>`
  display: flex;
  align-items: flex-start;
  gap: 6px;
  padding: 8px 12px;
  background: ${({ theme }) => theme.colors.bg.surface};
  border-radius: ${({ theme }) => theme.radii.md};
  font-size: 12px;
  color: ${({ theme, $tone }) =>
    $tone === 'error'
      ? theme.colors.status.error
      : $tone === 'warning'
        ? theme.colors.status.warning
        : theme.colors.text.muted};

  svg {
    flex-shrink: 0;
    margin-top: 1px;
  }
`;

const Spinner = styled(Loader2)`
  animation: dna-recording-spin 1s linear infinite;
  @keyframes dna-recording-spin {
    to {
      transform: rotate(360deg);
    }
  }
`;

function ElapsedTime({ since }: { since: string }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, []);
  const started = Date.parse(since);
  if (Number.isNaN(started)) return null;
  return <span>{formatElapsed(now - started)}</span>;
}

const WAITING: Record<RecorderAction, string> = {
  start: 'Starting...',
  resume: 'Starting...',
  pause: 'Pausing...',
  stop: 'Stopping...',
};

/**
 * Whose microphone the recording's sound comes from: the computer running
 * RV, or one on this computer, picked here and sent from the browser.
 */
type MicrophoneSource = 'rv' | 'local';

const SOURCE_KEY = 'dna-recording-microphone-source';

function readStoredSource(): MicrophoneSource {
  try {
    return localStorage.getItem(SOURCE_KEY) === 'local' ? 'local' : 'rv';
  } catch {
    return 'rv';
  }
}

interface RecordingStatusProps {
  sessionId: string | null | undefined;
  /** The square button of the collapsed sidebar. */
  collapsed?: boolean;
}

/**
 * The Recording button of the sidebar footer. Its dot shows whether the
 * session is being recorded; opening it shows that in words, with the
 * controls to start, pause and stop. The recording is made by whatever is
 * connected to record the session (RV, say), which these controls ask. The
 * clips themselves are on each version's Recordings tab. Renders nothing
 * when recording is off, for the deployment or for this user.
 */
export function RecordingStatus({
  sessionId,
  collapsed = false,
}: RecordingStatusProps) {
  const [open, setOpen] = useState(false);
  const { data: config } = useRecordingConfig();
  const recordingEnabled = useRecordingActive();
  const { data: recordings } = useSessionRecordings(sessionId);
  const { data: recorder } = useSessionRecorder(sessionId);
  const request = useRequestRecorder(sessionId);
  const retry = useRetryRecordingCut(sessionId);

  const [source, setSource] = useState<MicrophoneSource>(readStoredSource);
  const chooseSource = (value: string) => {
    const next: MicrophoneSource = value === 'local' ? 'local' : 'rv';
    setSource(next);
    try {
      localStorage.setItem(SOURCE_KEY, next);
    } catch {
      // Not remembered, which is all that is lost.
    }
  };
  const active = config != null && recordingEnabled;
  const mics = useAudioInputDevices(active && source === 'local');
  const localMic = useInRoomTranscription(sessionId ?? null);
  const { user } = useAuth();
  const userEmail = user?.email ?? null;
  const { data: userSettings } = useQuery<UserSettings>({
    queryKey: ['userSettings', userEmail],
    queryFn: () => apiHandler.getUserSettings({ userEmail: userEmail! }),
    enabled: active && userEmail != null,
    staleTime: 60000,
  });
  const language =
    userSettings?.transcription_language ?? DEFAULT_TRANSCRIPTION_LANGUAGE;

  const rolling = describePanel(
    recordings[recordings.length - 1],
    recorder
  ).mode;
  const { mutate: sendRequest } = request;
  const { status: localStatus, error: localError, stop: stopLocal } = localMic;

  // A start with the Local microphone is two steps: this browser starts
  // sending its microphone to DNA, and once DNA is transcribing it the
  // recorder is asked to start, taking its sound from there.
  const pendingLocal = useRef<'start' | 'resume' | null>(null);
  useEffect(() => {
    const action = pendingLocal.current;
    if (!action) return;
    if (localStatus === 'recording') {
      pendingLocal.current = null;
      sendRequest({ action, audio: 'live' }, { onError: () => stopLocal() });
    } else if (localStatus === 'idle' && localError) {
      pendingLocal.current = null;
    }
  }, [localStatus, localError, sendRequest, stopLocal]);

  // However the recording ends (here, in RV, or by someone else), this
  // browser's microphone goes with it.
  const wasRolling = useRef(false);
  useEffect(() => {
    if (rolling === 'recording') {
      wasRolling.current = true;
    } else if (wasRolling.current && rolling !== 'starting') {
      wasRolling.current = false;
      if (localStatus !== 'idle') stopLocal();
    }
  }, [rolling, localStatus, stopLocal]);

  if (!active) return null;

  const latest: RecordingSession | undefined =
    recordings[recordings.length - 1];
  const status = describePanel(latest, recorder);
  const { label, detail, color, pulse, mode } = status;
  // This browser's microphone is on but the recorder has not started yet.
  const localStarting =
    localMic.isActive && mode === 'idle' && !request.isPending;
  const waiting = request.isPending
    ? WAITING[request.variables.action]
    : localStarting
      ? WAITING.start
      : null;
  const micUnusable =
    source === 'local' &&
    (mics.status === 'denied' ||
      mics.status === 'no_devices' ||
      mics.status === 'unsupported');
  const begin = (action: 'start' | 'resume') => {
    if (source === 'rv') {
      request.mutate({ action, audio: 'recorder' });
      return;
    }
    if (micUnusable) return;
    request.reset();
    localMic.clearError();
    pendingLocal.current = action;
    if (localMic.status === 'recording') {
      // Already being sent (a resume straight after a pause).
      pendingLocal.current = null;
      request.mutate({ action, audio: 'live' });
      return;
    }
    localMic.start(
      mics.selectedId === DEFAULT_AUDIO_INPUT ? null : mics.selectedId,
      language
    );
  };
  const end = (action: 'pause' | 'stop') => {
    pendingLocal.current = null;
    if (localStarting) {
      localMic.stop();
      return;
    }
    request.mutate({ action });
  };
  // The choice is fixed for the length of a recording.
  const sourceLocked =
    mode === 'recording' ||
    mode === 'starting' ||
    request.isPending ||
    localMic.isActive;
  const canRetry = latest?.state === 'failed' && latest.segments.length === 0;
  // Like the Transcription button: the feature's name when idle, and once
  // recording a split button whose right half pauses and resumes.
  const iconColor =
    mode === 'recording'
      ? 'var(--red-9)'
      : mode === 'unavailable'
        ? 'var(--gray-8)'
        : color;
  const icon = <Video size={collapsed ? 18 : 14} color={iconColor} />;
  const live = mode === 'recording' || mode === 'paused';
  const renderTrigger = () => {
    if (collapsed) {
      return (
        <CollapsedTriggerButton
          type="button"
          aria-label={`Recording: ${label}`}
        >
          {icon}
          Rec
        </CollapsedTriggerButton>
      );
    }
    if (live) {
      return (
        <SplitButton
          onRightClick={() =>
            mode === 'paused' ? begin('resume') : end('pause')
          }
          rightSlot={
            mode === 'paused' ? (
              <Play size={14} aria-label="Resume recording" />
            ) : (
              <Pause size={14} aria-label="Pause recording" />
            )
          }
        >
          {icon}
          <Dot $color={color} $pulse={pulse} />
          {mode === 'paused' ? 'Paused' : 'Recording'}
        </SplitButton>
      );
    }
    return (
      <TriggerButton type="button" aria-label={`Recording: ${label}`}>
        {icon}
        {mode === 'starting' ? 'Starting…' : 'Recording'}
      </TriggerButton>
    );
  };

  return (
    <Popover.Root open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <div style={{ display: 'inline-block' }}>{renderTrigger()}</div>
      </PopoverTrigger>
      <Popover.Content side="top" align="start" sideOffset={8}>
        <Panel>
          <Text size="2" weight="medium">
            In-Room Recording
          </Text>
          <Text size="1" color="gray">
            Recording includes live transcription: the transcript appears on
            each version&apos;s Transcript tab as people speak.
          </Text>
          <div role="status">
            <StatusLine>
              <Flex align="center" gap="2">
                {waiting || status.busy ? (
                  <Spinner size={14} aria-hidden />
                ) : (
                  <Dot $color={color} $pulse={pulse} />
                )}
                {waiting ?? label}
              </Flex>
              {mode === 'recording' && latest?.state === 'recording' && (
                <ElapsedTime since={latest.t0} />
              )}
            </StatusLine>
            <Text as="p" size="1" color="gray" mt="1">
              {detail}
            </Text>
          </div>

          <FieldLabel id="recording-mic-source-label">Microphone</FieldLabel>
          <Select.Root
            value={source}
            onValueChange={chooseSource}
            disabled={sourceLocked}
          >
            <Select.Trigger aria-labelledby="recording-mic-source-label" />
            <Select.Content>
              <Select.Item value="rv">RV Session</Select.Item>
              <Select.Item value="local">Local</Select.Item>
            </Select.Content>
          </Select.Root>
          {source === 'rv' && (
            <Text size="1" color="gray">
              {mode === 'recording' && recorder.microphone
                ? `Microphone: ${recorder.microphone}`
                : 'The microphone of the computer running RV.'}
            </Text>
          )}
          {source === 'local' &&
            (mics.status === 'needs_permission' && !localMic.isActive ? (
              <>
                <Button
                  variant="soft"
                  onClick={() => void mics.requestAccess()}
                >
                  <Mic size={14} />
                  Allow microphone access
                </Button>
                <Text size="1" color="gray">
                  Your browser lists microphones once access is allowed.
                </Text>
              </>
            ) : (
              <Select.Root
                value={mics.selectedId}
                onValueChange={mics.select}
                disabled={mics.status !== 'ready' || sourceLocked}
              >
                <Select.Trigger aria-label="Local microphone" />
                <Select.Content>
                  <Select.Item value={DEFAULT_AUDIO_INPUT}>
                    System default
                  </Select.Item>
                  {mics.devices.map((device) => (
                    <Select.Item key={device.deviceId} value={device.deviceId}>
                      {device.label}
                    </Select.Item>
                  ))}
                </Select.Content>
              </Select.Root>
            ))}
          {source === 'local' && !localMic.isActive && (
            <>
              {mics.status === 'denied' && (
                <Notice role="alert" $tone="error">
                  <AlertCircle size={14} />
                  Microphone access is blocked. Allow it for this site in your
                  browser settings, then reopen this menu.
                </Notice>
              )}
              {mics.status === 'no_devices' && (
                <Notice role="alert">
                  <AlertCircle size={14} />
                  No microphone found. Connect one to continue.
                </Notice>
              )}
              {mics.status === 'unsupported' && (
                <Notice role="alert">
                  <AlertCircle size={14} />
                  This browser can&apos;t list microphones here. A local
                  microphone needs a secure (https or localhost) page.
                </Notice>
              )}
            </>
          )}
          {localMic.isActive && <LevelMeter />}
          {localMic.silent && (
            <Notice role="alert" $tone="warning">
              <AlertCircle size={14} />
              No sound for 30 seconds. Check the microphone is on and not muted.
            </Notice>
          )}
          {localMic.error && (
            <Notice role="alert" $tone="error">
              <AlertCircle size={14} />
              {localMic.error}
              {mode === 'recording'
                ? ' The recording continues without sound.'
                : ''}
            </Notice>
          )}

          {request.isError && !request.isPending && (
            <Notice role="alert" $tone="error">
              <AlertCircle size={14} />
              {describeRecorderError(request.error)}
            </Notice>
          )}

          {mode === 'unavailable' && (
            <Notice>
              <AlertCircle size={14} />
              No review player is connected to record from. In RV, tick DNA &gt;
              Let DNA Start and Stop Recording.
            </Notice>
          )}

          {mode === 'idle' && !localStarting && (
            <Button
              variant="solid"
              disabled={request.isPending || micUnusable}
              onClick={() => begin('start')}
            >
              <Circle size={14} />
              Start Recording
            </Button>
          )}
          {(mode === 'starting' || localStarting) && (
            <Button
              color="red"
              variant="soft"
              disabled={
                request.isPending && request.variables.action === 'stop'
              }
              onClick={() => end('stop')}
            >
              <Square size={14} />
              Cancel
            </Button>
          )}
          {/* Pause and resume are on the button itself; the collapsed
              sidebar's square button has no room for them, so there they
              are offered here. */}
          {live && (
            <Flex gap="2">
              {collapsed && (
                <Button
                  variant={mode === 'paused' ? 'solid' : 'soft'}
                  style={{ flex: 1 }}
                  disabled={request.isPending}
                  onClick={() =>
                    mode === 'paused' ? begin('resume') : end('pause')
                  }
                >
                  {mode === 'paused' ? <Play size={14} /> : <Pause size={14} />}
                  {mode === 'paused' ? 'Resume' : 'Pause'}
                </Button>
              )}
              <Button
                color="red"
                variant="soft"
                style={{ flex: 1 }}
                disabled={request.isPending}
                onClick={() => end('stop')}
              >
                <Square size={14} />
                Stop Recording
              </Button>
            </Flex>
          )}

          {mode !== 'unavailable' && (
            <Text size="1" color="gray">
              {recorderName(recorder)} connected
              {recorder.user ? ` (${recorder.user})` : ''}
            </Text>
          )}

          {canRetry && latest && (
            <Flex align="center" gap="2">
              <Button
                size="1"
                variant="soft"
                disabled={retry.isPending}
                onClick={() => retry.mutate(latest._id)}
              >
                Try again
              </Button>
              {retry.isError && (
                <Text size="1" color="red" role="alert">
                  Could not retry. The recording may have no media yet.
                </Text>
              )}
            </Flex>
          )}
        </Panel>
      </Popover.Content>
    </Popover.Root>
  );
}
