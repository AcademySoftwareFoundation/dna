import { describe, it, expect, vi, beforeEach } from 'vitest';
import type { ResolvedMeetingMode } from '@dna/core';
import type {
  UseAudioInputDevicesResult,
  UseInRoomTranscriptionResult,
} from '../hooks';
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
let inRoom: UseInRoomTranscriptionResult;
const IDLE_RECORDING = {
  status: 'idle',
  sessionId: null,
  error: null,
  startedAt: null,
  silent: false,
  reconnecting: false,
  connectionLost: false,
  isActive: false,
} as const;
let speakerDetection = false;

const useAudioInputDevices = vi.fn<
  (enabled: boolean) => UseAudioInputDevicesResult
>(() => audioInputs);

vi.mock('../hooks', () => ({
  DEFAULT_AUDIO_INPUT: 'default',
  useMeetingMode: () => meetingMode,
  useTranscriptionCapabilities: () => ({
    data: { in_room_speaker_detection: speakerDetection },
  }),
  useInRoomTranscription: () => inRoom,
  useInRoomLevel: () => undefined,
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
  const view = render(<TranscriptionMenu sessionId="s1" playlistId="42" />);
  fireEvent.click(screen.getByText('Transcription'));
  return view;
}

describe('TranscriptionMenu meeting mode', () => {
  beforeEach(() => {
    useAudioInputDevices.mockClear();
    localStorage.clear();
    speakerDetection = false;
    meetingMode = VIDEO_CONFERENCE;
    botStatus = 'idle';
    inRoom = {
      ...IDLE_RECORDING,
      start: vi.fn(),
      stop: vi.fn(),
      clearError: vi.fn(),
    };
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
  });

  it('starts recording the chosen microphone in the saved language', async () => {
    meetingMode = IN_ROOM;
    openMenu();
    // The language comes from user settings, loaded asynchronously.
    await screen.findByText('In-Room Transcription');
    await vi.waitFor(() => {
      fireEvent.click(
        screen.getByRole('button', { name: /start transcription/i })
      );
      expect(inRoom.start).toHaveBeenLastCalledWith('usb-1', 'en', null);
    });
  });

  it('asks how many people are speaking only when speakers are told apart', () => {
    meetingMode = IN_ROOM;
    const { unmount } = openMenu();
    expect(screen.queryByText('People speaking')).not.toBeInTheDocument();
    unmount();

    speakerDetection = true;
    openMenu();
    expect(screen.getByText('People speaking')).toBeInTheDocument();
    expect(screen.getByText('Not sure')).toBeInTheDocument();
  });

  it('starts with the remembered number of people', () => {
    meetingMode = IN_ROOM;
    speakerDetection = true;
    localStorage.setItem('dna-in-room-speaker-count', '2');
    openMenu();

    fireEvent.click(
      screen.getByRole('button', { name: /start transcription/i })
    );

    expect(vi.mocked(inRoom.start).mock.calls[0][2]).toBe(2);
  });

  it('ignores a remembered number of people when detection is off', () => {
    meetingMode = IN_ROOM;
    localStorage.setItem('dna-in-room-speaker-count', '2');
    openMenu();

    fireEvent.click(
      screen.getByRole('button', { name: /start transcription/i })
    );

    expect(vi.mocked(inRoom.start).mock.calls[0][2]).toBeNull();
  });

  it('sends no device id for the system default microphone', () => {
    meetingMode = IN_ROOM;
    audioInputs = { ...audioInputs, selectedId: 'default' };
    openMenu();

    fireEvent.click(
      screen.getByRole('button', { name: /start transcription/i })
    );

    expect(vi.mocked(inRoom.start).mock.calls[0][0]).toBeNull();
  });

  it('cannot start without a session to record into', () => {
    meetingMode = IN_ROOM;
    render(<TranscriptionMenu sessionId={null} playlistId="42" />);
    fireEvent.click(screen.getByText('Transcription'));

    expect(
      screen.getByRole('button', { name: /start transcription/i })
    ).toBeDisabled();
  });

  it('shows a live trigger and a stop button while recording', () => {
    meetingMode = IN_ROOM;
    inRoom = {
      ...inRoom,
      status: 'recording',
      sessionId: 's1',
      startedAt: Date.now() - 65_000,
      isActive: true,
    };
    render(<TranscriptionMenu sessionId="s1" playlistId="42" />);

    const live = screen.getByText('Live');
    expect(live.querySelector('.lucide-mic')).not.toBeNull();
    fireEvent.click(live);

    expect(screen.getByText('Recording')).toBeInTheDocument();
    expect(screen.getByText('1:05')).toBeInTheDocument();
    fireEvent.click(
      screen.getByRole('button', { name: /stop transcription/i })
    );
    expect(inRoom.stop).toHaveBeenCalledTimes(1);
  });

  it('keeps the recording controls if the mode is switched mid-recording', () => {
    meetingMode = VIDEO_CONFERENCE;
    inRoom = {
      ...inRoom,
      status: 'recording',
      sessionId: 's1',
      isActive: true,
    };
    render(<TranscriptionMenu sessionId="s1" playlistId="42" />);
    fireEvent.click(screen.getByText('Live'));

    expect(
      screen.getByRole('button', { name: /stop transcription/i })
    ).toBeInTheDocument();
    expect(
      screen.queryByPlaceholderText('Paste meeting URL...')
    ).not.toBeInTheDocument();
  });

  it('shows why a recording failed', () => {
    meetingMode = IN_ROOM;
    inRoom = { ...inRoom, error: 'The microphone was disconnected.' };
    openMenu();
    expect(
      screen.getByText('The microphone was disconnected.')
    ).toBeInTheDocument();
  });

  it('warns after a long silence', () => {
    meetingMode = IN_ROOM;
    inRoom = {
      ...inRoom,
      status: 'recording',
      sessionId: 's1',
      isActive: true,
      silent: true,
    };
    render(<TranscriptionMenu sessionId="s1" playlistId="42" />);
    fireEvent.click(screen.getByText('Live'));

    expect(screen.getByText(/no sound for 30 seconds/i)).toBeInTheDocument();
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
