import styled from 'styled-components';
import { AlertCircle, Mic } from 'lucide-react';
import { Button, Select, Text } from '@radix-ui/themes';
import { DEFAULT_AUDIO_INPUT, useAudioInputDevices } from '../hooks';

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

const Notice = styled.div`
  display: flex;
  align-items: flex-start;
  gap: 6px;
  padding: 8px 12px;
  background: ${({ theme }) => theme.colors.bg.surface};
  border-radius: ${({ theme }) => theme.radii.md};
  font-size: 12px;
  color: ${({ theme }) => theme.colors.text.muted};

  svg {
    flex-shrink: 0;
    margin-top: 1px;
  }
`;

/**
 * Transcription controls for In-Room meeting mode: pick the microphone that
 * will be recorded. Recording itself is not wired up yet, so Start is disabled.
 */
export function InRoomTranscriptionPanel() {
  const { status, devices, selectedId, select, requestAccess } =
    useAudioInputDevices(true);

  return (
    <Section>
      <FieldLabel id="in-room-mic-label">Microphone</FieldLabel>

      {status === 'needs_permission' ? (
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
          disabled={status !== 'ready'}
        >
          <Select.Trigger aria-labelledby="in-room-mic-label" />
          <Select.Content>
            <Select.Item value={DEFAULT_AUDIO_INPUT}>System default</Select.Item>
            {devices.map((device) => (
              <Select.Item key={device.deviceId} value={device.deviceId}>
                {device.label}
              </Select.Item>
            ))}
          </Select.Content>
        </Select.Root>
      )}

      {status === 'denied' && (
        <Notice role="alert">
          <AlertCircle size={14} />
          Microphone access is blocked. Allow it for this site in your browser
          settings, then reopen this menu.
        </Notice>
      )}
      {status === 'no_devices' && (
        <Notice role="alert">
          <AlertCircle size={14} />
          No microphone found. Connect one to continue.
        </Notice>
      )}
      {status === 'unsupported' && (
        <Notice role="alert">
          <AlertCircle size={14} />
          This browser can&apos;t list microphones here. In-room transcription
          needs a secure (https or localhost) page.
        </Notice>
      )}

      <Button variant="solid" disabled>
        <Mic size={14} />
        Start Transcription
      </Button>
      <Text size="1" color="gray">
        In-room recording isn&apos;t available yet. Your microphone choice is
        saved for when it is.
      </Text>
    </Section>
  );
}
