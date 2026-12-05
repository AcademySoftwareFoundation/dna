import { describe, it, expect, vi, beforeEach } from 'vitest';
import type { ResolvedMeetingMode } from '@dna/core';
import type { UseAudioInputDevicesResult } from '../hooks';
import { render, screen, fireEvent } from '../test/render';
import { TranscriptionMenu } from './TranscriptionMenu';

const VIDEO_CONFERENCE: ResolvedMeetingMode = {
  mode: 'video_conference',
  source: 'default',
  defaultMode: 'video_conference',
  inRoomAvailable: false,
};
const IN_ROOM: ResolvedMeetingMode = {
  mode: 'in_room',
  source: 'user',
  defaultMode: 'video_conference',
  inRoomAvailable: true,
};

let meetingMode: ResolvedMeetingMode = VIDEO_CONFERENCE;
let botStatus: string = 'idle';
let audioInputs: UseAudioInputDevicesResult;
const useAudioInputDevices = vi.fn<
  (enabled: boolean) => UseAudioInputDevicesResult
>(() => audioInputs);

vi.mock('../hooks', () => ({
  DEFAULT_AUDIO_INPUT: 'default',
  useMeetingMode: () => meetingMode,
  useAudioInputDevices: (enabled: boolean) => useAudioInputDevices(enabled),
  useSession: () => ({ data: undefined }),
  useTranscription: () => ({
    session: botStatus === 'idle' ? null : { status: botStatus },
    status: botStatus === 'idle' ? null : { status: botStatus },
    isDispatching: false,
    isStopping: false,
    error: null,
    dispatchBot: vi.fn(),
    stopBot: vi.fn(),
    clearSession: vi.fn(),
  }),
  useTranscriptionExtension: () => ({
    available: false,
    installState: 'unknown',
    connection: 'disconnected',
    installUrl: '',
    isActivating: false,
    error: null,
    activate: vi.fn(),
  }),
}));

vi.mock('../contexts/AuthContext', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../contexts/AuthContext')>()),
  useAuth: () => ({ user: { email: 'me@example.com' } }),
}));

vi.mock('../api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api')>();
  vi.spyOn(actual.apiHandler, 'getUserSettings').mockResolvedValue({
    transcription_language: 'en',
  } as Awaited<ReturnType<typeof actual.apiHandler.getUserSettings>>);
  return actual;
});

function openMenu() {
  render(<TranscriptionMenu sessionId="s1" playlistId="42" />);
  fireEvent.click(screen.getByText('Transcription'));
}

describe('TranscriptionMenu meeting mode', () => {
  beforeEach(() => {
    useAudioInputDevices.mockClear();
    meetingMode = VIDEO_CONFERENCE;
    botStatus = 'idle';
    audioInputs = {
      status: 'ready',
      devices: [{ deviceId: 'usb-1', label: 'H1essential' }],
      selectedId: 'usb-1',
      select: vi.fn(),
      requestAccess: vi.fn(),
    };
  });

  it('shows the meeting link flow in Video Conference mode and never touches microphones', () => {
    openMenu();

    const trigger = screen.getByText('Transcription');
    expect(trigger.querySelector('.lucide-phone')).not.toBeNull();
    expect(trigger.querySelector('.lucide-mic')).toBeNull();

    expect(screen.getByText('Meeting Transcription')).toBeInTheDocument();
    expect(
      screen.getByPlaceholderText('Paste meeting URL...')
    ).toBeInTheDocument();
    expect(screen.queryByText('Microphone')).not.toBeInTheDocument();
    expect(useAudioInputDevices).not.toHaveBeenCalled();
  });

  it('swaps the meeting link for a microphone picker in In-Room mode', () => {
    meetingMode = IN_ROOM;
    openMenu();

    const trigger = screen.getByText('Transcription');
    expect(trigger.querySelector('.lucide-mic')).not.toBeNull();
    expect(trigger.querySelector('.lucide-phone')).toBeNull();
    expect(screen.getByText('In-Room Transcription')).toBeInTheDocument();
    expect(
      screen.queryByPlaceholderText('Paste meeting URL...')
    ).not.toBeInTheDocument();
    expect(screen.getByText('Microphone')).toBeInTheDocument();
    expect(screen.getByText('H1essential')).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: /start transcription/i })
    ).toBeDisabled();
  });

  it('asks for microphone access when the browser hides device names', () => {
    meetingMode = IN_ROOM;
    audioInputs = { ...audioInputs, status: 'needs_permission', devices: [] };
    openMenu();

    fireEvent.click(
      screen.getByRole('button', { name: /allow microphone access/i })
    );

    expect(audioInputs.requestAccess).toHaveBeenCalledTimes(1);
  });

  it('keeps the bot controls while a bot is live, even in In-Room mode', () => {
    meetingMode = IN_ROOM;
    botStatus = 'transcribing';
    render(<TranscriptionMenu sessionId="s1" playlistId="42" />);
    fireEvent.click(screen.getByText('Live'));

    expect(
      screen.getByRole('button', { name: /stop transcription/i })
    ).toBeInTheDocument();
    expect(screen.queryByText('Microphone')).not.toBeInTheDocument();
  });
});
