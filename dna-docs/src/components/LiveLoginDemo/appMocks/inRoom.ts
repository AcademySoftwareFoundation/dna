import {useEffect} from 'react';
import {DEMO_DEFAULT_MIC, useTranscriptionDemo} from './transcription';

// Stands in for the app's hooks module when InRoomTranscriptionPanel imports
// it (see plugins/dna-app-embed.ts): a pretend pair of microphones and a
// pretend input level, so the in-room demo needs no microphone access. The
// real hooks module would also pull in Vite-only `import.meta.env`.

export const DEFAULT_AUDIO_INPUT = DEMO_DEFAULT_MIC;

/** The microphones the demo's picker lists, besides "System default". */
export const DEMO_MICROPHONES = [
  {deviceId: 'demo-table-mic', label: 'Table microphone'},
  {deviceId: 'demo-built-in-mic', label: 'Built-in microphone'},
];

export function useAudioInputDevices(_enabled: boolean) {
  const {micId, setMicId} = useTranscriptionDemo();
  return {
    status: 'ready' as const,
    devices: DEMO_MICROPHONES,
    selectedId: micId,
    select: setMicId,
    requestAccess: async () => undefined,
  };
}

/** A level that moves like speech while the pretend recorder is live. */
export function useInRoomLevel(onLevel: (peak: number) => void): void {
  const {inRoomStatus} = useTranscriptionDemo();
  useEffect(() => {
    if (inRoomStatus !== 'recording') {
      onLevel(0);
      return;
    }
    let level = 0.1;
    const timer = setInterval(() => {
      // Drifts rather than jumps, with the odd pause between phrases.
      level = Math.random() < 0.12 ? 0.004 : Math.min(0.6, Math.max(0.03, level + (Math.random() - 0.5) * 0.25));
      onLevel(level);
    }, 100);
    return () => clearInterval(timer);
  }, [inRoomStatus, onLevel]);
}
