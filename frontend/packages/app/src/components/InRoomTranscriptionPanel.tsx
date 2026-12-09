import { useCallback, useEffect, useRef, useState } from 'react';
import styled from 'styled-components';
import { AlertCircle, Loader2, Mic, MicOff } from 'lucide-react';
import { Button, Select, Text } from '@radix-ui/themes';
import { levelToMeter } from '@dna/core';
import {
  DEFAULT_AUDIO_INPUT,
  useAudioInputDevices,
  useInRoomLevel,
  type UseInRoomTranscriptionResult,
} from '../hooks';

interface InRoomTranscriptionPanelProps {
  recording: UseInRoomTranscriptionResult;
  /** ISO 639-1 code from Settings, or '' to auto-detect. */
  language: string;
  /** False when there is no session to record into yet. */
  canStart: boolean;
  isPaused: boolean;
  /** Whether this deployment tells speakers apart; hides the people count. */
  speakerDetection?: boolean;
}

const SPEAKER_COUNT_KEY = 'dna-in-room-speaker-count';
const SPEAKER_COUNT_UNKNOWN = 'auto';
const SPEAKER_COUNTS = [2, 3, 4, 5, 6, 7, 8, 9, 10];

function readStoredSpeakerCount(): string {
  try {
    const stored = localStorage.getItem(SPEAKER_COUNT_KEY);
    return stored && SPEAKER_COUNTS.includes(Number(stored))
      ? stored
      : SPEAKER_COUNT_UNKNOWN;
  } catch {
    return SPEAKER_COUNT_UNKNOWN;
  }
}

const Section = styled.div`
  display: flex;
  flex-direction: column;
  gap: 8px;
`;

const FieldLabel = styled.label`
  font-size: 12px;
  font-weight: 500;
  color: ${({ theme }) => theme.colors.text.secondary};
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

const StatusLine = styled.div`
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 13px;
  color: ${({ theme }) => theme.colors.text.secondary};
  font-variant-numeric: tabular-nums;
`;

const MeterTrack = styled.div`
  height: 6px;
  border-radius: 3px;
  background: ${({ theme }) => theme.colors.bg.surface};
  overflow: hidden;
`;

const MeterFill = styled.div`
  height: 100%;
  width: 100%;
  transform-origin: left;
  transform: scaleX(0);
  background: ${({ theme }) => theme.colors.status.success};
  transition: transform 100ms linear;
`;

const Spinner = styled(Loader2)`
  animation: in-room-spin 1s linear infinite;
  @keyframes in-room-spin {
    to {
      transform: rotate(360deg);
    }
  }
`;

function formatElapsed(ms: number): string {
  const total = Math.max(0, Math.floor(ms / 1000));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const mm = h > 0 ? String(m).padStart(2, '0') : String(m);
  return `${h > 0 ? `${h}:` : ''}${mm}:${String(s).padStart(2, '0')}`;
}

/** Live input level. Writes to the DOM directly: ten updates a second is
 *  too chatty to push through React state. */
function LevelMeter() {
  const fillRef = useRef<HTMLDivElement>(null);
  const onLevel = useCallback((peak: number) => {
    if (fillRef.current) {
      fillRef.current.style.transform = `scaleX(${levelToMeter(peak)})`;
    }
  }, []);
  useInRoomLevel(onLevel);
  return (
    <MeterTrack role="presentation">
      <MeterFill ref={fillRef} />
    </MeterTrack>
  );
}

function ElapsedTime({ startedAt }: { startedAt: number }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, []);
  return <span>{formatElapsed(now - startedAt)}</span>;
}

/**
 * Transcription controls for In-Room meeting mode: pick a microphone, start
 * and stop recording, and watch the input level while it runs.
 */
export function InRoomTranscriptionPanel({
  recording,
  language,
  canStart,
  isPaused,
  speakerDetection = false,
}: InRoomTranscriptionPanelProps) {
  const [speakerCount, setSpeakerCount] = useState(readStoredSpeakerCount);
  const selectSpeakerCount = (value: string) => {
    setSpeakerCount(value);
    try {
      localStorage.setItem(SPEAKER_COUNT_KEY, value);
    } catch {
      // Remembering the choice is a convenience only.
    }
  };
  const { status, devices, selectedId, select, requestAccess } =
    useAudioInputDevices(true);
  const { isActive } = recording;
  const isStarting = recording.status === 'starting';

  const handleStart = () =>
    recording.start(
      selectedId === DEFAULT_AUDIO_INPUT ? null : selectedId,
      language,
      speakerDetection && speakerCount !== SPEAKER_COUNT_UNKNOWN
        ? Number(speakerCount)
        : null
    );

  return (
    <Section>
      <FieldLabel id="in-room-mic-label">Microphone</FieldLabel>

      {status === 'needs_permission' && !isActive ? (
        <>
          <Button variant="soft" onClick={() => void requestAccess()}>
            <Mic size={14} />
            Allow microphone access
          </Button>
          <Text size="1" color="gray">
            Your browser lists microphones once access is allowed.
          </Text>
        </>
      ) : (
        <Select.Root
          value={selectedId}
          onValueChange={select}
          disabled={status !== 'ready' || isActive}
        >
          <Select.Trigger aria-labelledby="in-room-mic-label" />
          <Select.Content>
            <Select.Item value={DEFAULT_AUDIO_INPUT}>
              System default
            </Select.Item>
            {devices.map((device) => (
              <Select.Item key={device.deviceId} value={device.deviceId}>
                {device.label}
              </Select.Item>
            ))}
          </Select.Content>
        </Select.Root>
      )}

      {speakerDetection && (
        <>
          <FieldLabel id="in-room-speakers-label">People speaking</FieldLabel>
          <Select.Root
            value={speakerCount}
            onValueChange={selectSpeakerCount}
            disabled={isActive}
          >
            <Select.Trigger aria-labelledby="in-room-speakers-label" />
            <Select.Content>
              <Select.Item value={SPEAKER_COUNT_UNKNOWN}>Not sure</Select.Item>
              {SPEAKER_COUNTS.map((count) => (
                <Select.Item key={count} value={String(count)}>
                  {count}
                </Select.Item>
              ))}
            </Select.Content>
          </Select.Root>
          {!isActive && (
            <Text size="1" color="gray">
              Setting this keeps one person from being split into several
              speakers.
            </Text>
          )}
        </>
      )}

      {!isActive && status === 'denied' && (
        <Notice role="alert" $tone="error">
          <AlertCircle size={14} />
          Microphone access is blocked. Allow it for this site in your browser
          settings, then reopen this menu.
        </Notice>
      )}
      {!isActive && status === 'no_devices' && (
        <Notice role="alert">
          <AlertCircle size={14} />
          No microphone found. Connect one to continue.
        </Notice>
      )}
      {!isActive && status === 'unsupported' && (
        <Notice role="alert">
          <AlertCircle size={14} />
          This browser can&apos;t list microphones here. In-room transcription
          needs a secure (https or localhost) page.
        </Notice>
      )}

      {isActive && (
        <>
          <StatusLine>
            <span style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              {isStarting && <Spinner size={14} aria-hidden />}
              {isStarting
                ? 'Starting…'
                : recording.connectionLost
                  ? 'Reconnecting to DNA…'
                  : recording.reconnecting
                    ? 'Reconnecting to transcriber…'
                    : isPaused
                      ? 'Paused'
                      : 'Recording'}
            </span>
            {recording.startedAt != null && (
              <ElapsedTime startedAt={recording.startedAt} />
            )}
          </StatusLine>
          <LevelMeter />
        </>
      )}

      {isStarting && (
        <Text size="1" color="gray">
          The first start after the transcription server restarts can take a
          minute or two while it loads its model.
        </Text>
      )}
      {recording.silent && (
        <Notice role="alert" $tone="warning">
          <AlertCircle size={14} />
          No sound for 30 seconds. Check the microphone is on and not muted.
        </Notice>
      )}
      {recording.error && (
        <Notice role="alert" $tone="error">
          <AlertCircle size={14} />
          {recording.error}
        </Notice>
      )}

      {isActive ? (
        <Button color="red" variant="soft" onClick={recording.stop}>
          <MicOff size={14} />
          {isStarting ? 'Cancel' : 'Stop Transcription'}
        </Button>
      ) : (
        <Button
          variant="solid"
          onClick={handleStart}
          disabled={
            !canStart ||
            status === 'denied' ||
            status === 'no_devices' ||
            status === 'unsupported'
          }
        >
          <Mic size={14} />
          Start Transcription
        </Button>
      )}
    </Section>
  );
}
