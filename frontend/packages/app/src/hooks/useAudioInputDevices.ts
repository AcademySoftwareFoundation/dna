import { useCallback, useEffect, useState } from 'react';

const DEVICE_KEY = 'dna-in-room-audio-input';

/** Value of the "system default" option; no `deviceId` constraint is sent. */
export const DEFAULT_AUDIO_INPUT = 'default';

export interface AudioInputDevice {
  deviceId: string;
  label: string;
}

/**
 * - `unsupported`: no `mediaDevices` (insecure origin or very old browser).
 * - `needs_permission`: inputs exist but the browser hides their names until
 *   microphone access is granted.
 * - `denied`: the user or a policy blocked microphone access.
 * - `ready`: named inputs are listed.
 * - `no_devices`: access is fine but no input is connected.
 */
export type AudioInputStatus =
  | 'loading'
  | 'unsupported'
  | 'needs_permission'
  | 'denied'
  | 'ready'
  | 'no_devices';

export interface UseAudioInputDevicesResult {
  status: AudioInputStatus;
  devices: AudioInputDevice[];
  /** Selected deviceId, or `DEFAULT_AUDIO_INPUT`. Remembered across reloads. */
  selectedId: string;
  select: (deviceId: string) => void;
  /** Prompt for microphone access so device names become visible. */
  requestAccess: () => Promise<void>;
}

function readStoredDevice(): string {
  try {
    return localStorage.getItem(DEVICE_KEY) ?? DEFAULT_AUDIO_INPUT;
  } catch {
    return DEFAULT_AUDIO_INPUT;
  }
}

/**
 * List microphones for in-room transcription and remember the chosen one.
 * Pass `enabled: false` to leave the media APIs untouched (video conference
 * mode never asks about microphones).
 */
export function useAudioInputDevices(
  enabled: boolean
): UseAudioInputDevicesResult {
  const [status, setStatus] = useState<AudioInputStatus>('loading');
  const [devices, setDevices] = useState<AudioInputDevice[]>([]);
  const [selectedId, setSelectedId] = useState(readStoredDevice);

  const refresh = useCallback(async () => {
    const media = navigator.mediaDevices;
    if (!media?.enumerateDevices) {
      setStatus('unsupported');
      return;
    }
    try {
      const inputs = (await media.enumerateDevices()).filter(
        (d) => d.kind === 'audioinput'
      );
      // Before access is granted browsers report inputs with empty labels
      // (and often empty ids), which is no use in a picker.
      const named = inputs.filter(
        (d) => d.label && d.deviceId && d.deviceId !== 'default'
      );
      setDevices(named.map((d) => ({ deviceId: d.deviceId, label: d.label })));
      if (named.length > 0) {
        setStatus('ready');
      } else {
        setStatus((prev) =>
          prev === 'denied'
            ? 'denied'
            : inputs.length > 0
              ? 'needs_permission'
              : 'no_devices'
        );
      }
    } catch {
      setStatus('unsupported');
    }
  }, []);

  useEffect(() => {
    if (!enabled) return;
    void refresh();
    const media = navigator.mediaDevices;
    if (!media?.addEventListener) return;
    // Fires when a USB recorder is plugged in or pulled mid-review.
    const onChange = () => void refresh();
    media.addEventListener('devicechange', onChange);
    return () => media.removeEventListener('devicechange', onChange);
  }, [enabled, refresh]);

  const requestAccess = useCallback(async () => {
    const media = navigator.mediaDevices;
    if (!media?.getUserMedia) {
      setStatus('unsupported');
      return;
    }
    try {
      const stream = await media.getUserMedia({ audio: true });
      // Only the permission is wanted here; release the microphone at once.
      stream.getTracks().forEach((track) => track.stop());
      setStatus('loading');
    } catch {
      setStatus('denied');
      return;
    }
    await refresh();
  }, [refresh]);

  const select = useCallback((deviceId: string) => {
    setSelectedId(deviceId);
    try {
      localStorage.setItem(DEVICE_KEY, deviceId);
    } catch {
      // Private mode: the choice just won't be remembered.
    }
  }, []);

  // A remembered device that has been unplugged falls back to the default
  // without overwriting the saved choice, so it returns when plugged back in.
  const effectiveId =
    selectedId === DEFAULT_AUDIO_INPUT ||
    devices.some((d) => d.deviceId === selectedId)
      ? selectedId
      : DEFAULT_AUDIO_INPUT;

  return { status, devices, selectedId: effectiveId, select, requestAccess };
}
