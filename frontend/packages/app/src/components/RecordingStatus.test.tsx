import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import userEvent from '@testing-library/user-event';
import type { RecordingSession } from '@dna/core';
import { render, screen, waitFor } from '../test/render';
import { RecordingStatus } from './RecordingStatus';
import { describeRecording } from './recordingText';
import { apiHandler } from '../api';
import { inRoomRecorder, type InRoomState } from '../inRoom/inRoomRecorder';

/** Puts the tab's microphone recorder in a state, as its own start would. */
function setLocalMic(patch: Partial<InRoomState>) {
  (
    inRoomRecorder as unknown as {
      setState: (patch: Partial<InRoomState>) => void;
    }
  ).setState(patch);
}

function stubMicrophones(devices: { deviceId: string; label: string }[]) {
  vi.stubGlobal('navigator', {
    ...navigator,
    mediaDevices: {
      enumerateDevices: async () =>
        devices.map((d) => ({ ...d, kind: 'audioinput' })),
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
    },
  });
}

function recording(
  overrides: Partial<RecordingSession> = {}
): RecordingSession {
  return {
    _id: 'rec1',
    session_id: 's1',
    source: 'rv',
    state: 'recording',
    t0: '2026-12-23T10:00:00Z',
    started_by: 'u@test.com',
    segments: [],
    ...overrides,
  };
}

describe('describeRecording', () => {
  it('has a label for every state', () => {
    expect(describeRecording(recording()).label).toBe('Recording');
    expect(
      describeRecording(recording({ state: 'awaiting_media' })).label
    ).toBe('Recording stopped');
    expect(describeRecording(recording({ state: 'segmenting' })).label).toBe(
      'Cutting clips'
    );
    expect(
      describeRecording(recording({ state: 'failed', error: 'ffmpeg broke' }))
        .detail
    ).toBe('ffmpeg broke');
    expect(describeRecording(recording({ state: 'ready' })).detail).toMatch(
      /no clips were cut/
    );
  });
});

describe('RecordingStatus', () => {
  beforeEach(() => {
    vi.spyOn(apiHandler, 'getRecordingConfig').mockResolvedValue({
      root: '/recordings',
      allow_any_path: false,
    });
    // Recording is only on for In-Room meetings.
    vi.spyOn(apiHandler, 'getTranscriptionCapabilities').mockResolvedValue({
      meeting_modes: ['video_conference', 'in_room'],
      default_meeting_mode: 'in_room',
    });
    vi.spyOn(apiHandler, 'getRecordingClipThumbnailUrl').mockImplementation(
      async (c) => `blob:${c.version_id}-${c.clip_index}`
    );
    vi.spyOn(apiHandler, 'getSessionRecorder').mockResolvedValue({
      connected: false,
    });
  });

  afterEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    setLocalMic({ status: 'idle', sessionId: null, error: null });
  });

  describe('with the Local microphone', () => {
    const connected = { connected: true, source: 'rv' };

    beforeEach(() => {
      localStorage.setItem('dna-recording-microphone-source', 'local');
      vi.spyOn(apiHandler, 'getSessionRecordings').mockResolvedValue([]);
      vi.spyOn(apiHandler, 'getSessionRecorder').mockResolvedValue(connected);
    });

    it("sends this browser's microphone to DNA, then starts the recorder on it", async () => {
      stubMicrophones([{ deviceId: 'usb1', label: 'USB Mic' }]);
      const start = vi
        .spyOn(inRoomRecorder, 'start')
        .mockImplementation(async (options) => {
          setLocalMic({ status: 'starting', sessionId: options.sessionId });
        });
      const request = vi
        .spyOn(apiHandler, 'requestRecorder')
        .mockResolvedValue(connected);
      render(<RecordingStatus sessionId="s1" />);

      await userEvent.click(await screen.findByRole('button'));
      expect(
        await screen.findByRole('combobox', { name: 'Local microphone' })
      ).toBeEnabled();
      await userEvent.click(
        screen.getByRole('button', { name: 'Start Recording' })
      );
      expect(start).toHaveBeenCalledWith(
        expect.objectContaining({ sessionId: 's1', deviceId: null })
      );
      // Not until DNA is transcribing the microphone.
      expect(await screen.findByText('Starting...')).toBeInTheDocument();
      expect(request).not.toHaveBeenCalled();

      setLocalMic({ status: 'recording' });
      await waitFor(() =>
        expect(request).toHaveBeenCalledWith('s1', 'start', 'live')
      );
    });

    it('lets a start be cancelled while the microphone is still starting', async () => {
      stubMicrophones([{ deviceId: 'usb1', label: 'USB Mic' }]);
      vi.spyOn(inRoomRecorder, 'start').mockImplementation(async (options) => {
        setLocalMic({ status: 'starting', sessionId: options.sessionId });
      });
      const stop = vi.spyOn(inRoomRecorder, 'stop');
      const request = vi.spyOn(apiHandler, 'requestRecorder');
      render(<RecordingStatus sessionId="s1" />);

      await userEvent.click(await screen.findByRole('button'));
      await screen.findByRole('combobox', { name: 'Local microphone' });
      await userEvent.click(
        screen.getByRole('button', { name: 'Start Recording' })
      );
      await userEvent.click(
        await screen.findByRole('button', { name: 'Cancel' })
      );
      expect(stop).toHaveBeenCalled();
      expect(request).not.toHaveBeenCalled();
      expect(
        await screen.findByRole('button', { name: 'Start Recording' })
      ).toBeInTheDocument();
    });

    it('closes the microphone again when the recorder will not start', async () => {
      stubMicrophones([{ deviceId: 'usb1', label: 'USB Mic' }]);
      vi.spyOn(inRoomRecorder, 'start').mockImplementation(async (options) => {
        setLocalMic({ status: 'recording', sessionId: options.sessionId });
      });
      const stop = vi.spyOn(inRoomRecorder, 'stop');
      vi.spyOn(apiHandler, 'requestRecorder').mockRejectedValue({
        response: { status: 409, data: { detail: 'RV is already recording.' } },
      });
      render(<RecordingStatus sessionId="s1" />);

      await userEvent.click(await screen.findByRole('button'));
      await screen.findByRole('combobox', { name: 'Local microphone' });
      await userEvent.click(
        screen.getByRole('button', { name: 'Start Recording' })
      );
      await waitFor(() => expect(stop).toHaveBeenCalled());
      expect(await screen.findByRole('alert')).toHaveTextContent(
        'RV is already recording.'
      );
    });

    it('will not start without a microphone', async () => {
      stubMicrophones([]);
      render(<RecordingStatus sessionId="s1" />);

      await userEvent.click(await screen.findByRole('button'));
      expect(
        await screen.findByText(/No microphone found/)
      ).toBeInTheDocument();
      expect(
        screen.getByRole('button', { name: 'Start Recording' })
      ).toBeDisabled();
    });
  });

  it('renders nothing when the deployment has recording off', async () => {
    vi.spyOn(apiHandler, 'getRecordingConfig').mockResolvedValue(null);
    const list = vi.spyOn(apiHandler, 'getSessionRecordings');
    render(<RecordingStatus sessionId="s1" />);
    await waitFor(() =>
      expect(apiHandler.getRecordingConfig).toHaveBeenCalled()
    );
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
    expect(list).not.toHaveBeenCalled();
  });

  it('renders nothing when the user has turned recording off', async () => {
    localStorage.setItem('dna-recording-enabled', 'false');
    const list = vi.spyOn(apiHandler, 'getSessionRecordings');
    render(<RecordingStatus sessionId="s1" />);
    await waitFor(() =>
      expect(apiHandler.getRecordingConfig).toHaveBeenCalled()
    );
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
    expect(list).not.toHaveBeenCalled();
  });

  it('renders nothing when the meeting type is not In-Room', async () => {
    const capabilities = vi
      .spyOn(apiHandler, 'getTranscriptionCapabilities')
      .mockResolvedValue({
        meeting_modes: ['video_conference', 'in_room'],
        default_meeting_mode: 'video_conference',
      });
    const list = vi.spyOn(apiHandler, 'getSessionRecordings');
    render(<RecordingStatus sessionId="s1" />);
    await waitFor(() => expect(capabilities).toHaveBeenCalled());
    await waitFor(() =>
      expect(apiHandler.getRecordingConfig).toHaveBeenCalled()
    );
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
    expect(list).not.toHaveBeenCalled();
  });

  it('is a Recording button even before anything is recorded', async () => {
    vi.spyOn(apiHandler, 'getSessionRecordings').mockResolvedValue([]);
    render(<RecordingStatus sessionId="s1" />);

    const button = await screen.findByRole('button', {
      name: 'Recording: Not recording',
    });
    expect(button).toHaveTextContent('Recording');
    await userEvent.click(button);
    expect(await screen.findByRole('status')).toHaveTextContent(
      'Not recording'
    );
  });

  it('says how to connect a recorder when there is none', async () => {
    vi.spyOn(apiHandler, 'getSessionRecordings').mockResolvedValue([]);
    render(<RecordingStatus sessionId="s1" />);

    await userEvent.click(await screen.findByRole('button'));
    expect(
      await screen.findByText(/No review player is connected/)
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: 'Start Recording' })
    ).not.toBeInTheDocument();
  });

  it('starts a recording through the connected recorder', async () => {
    vi.spyOn(apiHandler, 'getSessionRecordings').mockResolvedValue([]);
    vi.spyOn(apiHandler, 'getSessionRecorder').mockResolvedValue({
      connected: true,
      source: 'rv',
      user: 'driver@test.com',
    });
    const request = vi
      .spyOn(apiHandler, 'requestRecorder')
      .mockResolvedValue({ connected: true });
    render(<RecordingStatus sessionId="s1" />);

    await userEvent.click(await screen.findByRole('button'));
    expect(
      await screen.findByText('RV connected (driver@test.com)')
    ).toBeInTheDocument();
    await userEvent.click(
      screen.getByRole('button', { name: 'Start Recording' })
    );
    expect(request).toHaveBeenCalledWith('s1', 'start', 'recorder');
  });

  it('offers Stop while recording, with what the microphone is doing', async () => {
    vi.spyOn(apiHandler, 'getSessionRecordings').mockResolvedValue([
      recording({ state: 'recording' }),
    ]);
    vi.spyOn(apiHandler, 'getSessionRecorder').mockResolvedValue({
      connected: true,
      source: 'rv',
      phase: 'recording',
      microphone: 'Recording and transcribing',
    });
    const request = vi
      .spyOn(apiHandler, 'requestRecorder')
      .mockResolvedValue({ connected: true, paused: true });
    render(<RecordingStatus sessionId="s1" />);

    // Recording: a split button, whose right half pauses.
    await screen.findByLabelText('Pause recording');
    await userEvent.click(screen.getByText('Recording'));
    expect(
      await screen.findByText('Microphone: Recording and transcribing')
    ).toBeInTheDocument();
    // Pause is on the button itself, so the panel only offers Stop.
    expect(
      screen.queryByRole('button', { name: 'Pause' })
    ).not.toBeInTheDocument();
    await userEvent.click(
      screen.getByRole('button', { name: 'Stop Recording' })
    );
    expect(request).toHaveBeenCalledWith('s1', 'stop');
  });

  it('offers Stop while paused, with Resume on the button', async () => {
    vi.spyOn(apiHandler, 'getSessionRecordings').mockResolvedValue([
      recording({ state: 'awaiting_media' }),
    ]);
    vi.spyOn(apiHandler, 'getSessionRecorder').mockResolvedValue({
      connected: true,
      source: 'rv',
      paused: true,
      phase: 'uploading',
      progress: 40,
    });
    const request = vi
      .spyOn(apiHandler, 'requestRecorder')
      .mockResolvedValue({ connected: true });
    render(<RecordingStatus sessionId="s1" />);

    await screen.findByLabelText('Resume recording');
    await userEvent.click(screen.getByText('Paused'));
    expect(
      await screen.findByRole('button', { name: 'Stop Recording' })
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: 'Resume' })
    ).not.toBeInTheDocument();
    await userEvent.click(screen.getByLabelText('Resume recording'));
    expect(request).toHaveBeenCalledWith('s1', 'resume', 'recorder');
  });

  it('offers Pause in the panel of the collapsed sidebar, which has no split button', async () => {
    vi.spyOn(apiHandler, 'getSessionRecordings').mockResolvedValue([
      recording({ state: 'recording' }),
    ]);
    vi.spyOn(apiHandler, 'getSessionRecorder').mockResolvedValue({
      connected: true,
      source: 'rv',
      phase: 'recording',
    });
    const request = vi
      .spyOn(apiHandler, 'requestRecorder')
      .mockResolvedValue({ connected: true, paused: true });
    render(<RecordingStatus sessionId="s1" collapsed />);

    await userEvent.click(
      await screen.findByRole('button', { name: 'Recording: Recording' })
    );
    await userEvent.click(await screen.findByRole('button', { name: 'Pause' }));
    expect(request).toHaveBeenCalledWith('s1', 'pause');
  });

  it('pauses and resumes from the right half of the button', async () => {
    vi.spyOn(apiHandler, 'getSessionRecordings').mockResolvedValue([
      recording({ state: 'recording' }),
    ]);
    vi.spyOn(apiHandler, 'getSessionRecorder').mockResolvedValue({
      connected: true,
      source: 'rv',
      phase: 'recording',
    });
    const request = vi
      .spyOn(apiHandler, 'requestRecorder')
      .mockResolvedValue({ connected: true, paused: true });
    render(<RecordingStatus sessionId="s1" />);

    await userEvent.click(await screen.findByLabelText('Pause recording'));
    expect(request).toHaveBeenCalledWith('s1', 'pause');
    // The panel stays shut: the half-button acts on its own.
    expect(screen.queryByText('In-Room Recording')).not.toBeInTheDocument();
  });

  it('shows why a request failed', async () => {
    vi.spyOn(apiHandler, 'getSessionRecordings').mockResolvedValue([]);
    vi.spyOn(apiHandler, 'getSessionRecorder').mockResolvedValue({
      connected: true,
      source: 'rv',
    });
    vi.spyOn(apiHandler, 'requestRecorder').mockRejectedValue({
      response: { data: { detail: 'No microphone was found.' } },
    });
    render(<RecordingStatus sessionId="s1" />);

    await userEvent.click(await screen.findByRole('button'));
    await userEvent.click(
      await screen.findByRole('button', { name: 'Start Recording' })
    );
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'No microphone was found.'
    );
  });

  it('lets a start that is still checking the microphone be cancelled', async () => {
    vi.spyOn(apiHandler, 'getSessionRecordings').mockResolvedValue([]);
    vi.spyOn(apiHandler, 'getSessionRecorder').mockResolvedValue({
      connected: true,
      source: 'rv',
      phase: 'starting',
    });
    const request = vi
      .spyOn(apiHandler, 'requestRecorder')
      .mockResolvedValue({ connected: true });
    render(<RecordingStatus sessionId="s1" />);

    await userEvent.click(
      await screen.findByRole('button', { name: 'Recording: Starting...' })
    );
    await userEvent.click(
      await screen.findByRole('button', { name: 'Cancel' })
    );
    expect(request).toHaveBeenCalledWith('s1', 'stop');
  });

  it('says a recording made in RV is on its way before DNA has it', async () => {
    vi.spyOn(apiHandler, 'getSessionRecordings').mockResolvedValue([
      recording({ state: 'awaiting_media' }),
    ]);
    vi.spyOn(apiHandler, 'getSessionRecorder').mockResolvedValue({
      connected: true,
      source: 'rv',
      phase: 'uploading',
      progress: 40,
    });
    render(<RecordingStatus sessionId="s1" />);

    await userEvent.click(
      await screen.findByRole('button', {
        name: 'Recording: Sending the recording to DNA 40%',
      })
    );
    // A new recording can start while the last one is still being sent.
    expect(
      await screen.findByRole('button', { name: 'Start Recording' })
    ).toBeEnabled();
  });

  it('points to the Recordings tab for the clips instead of listing them', async () => {
    const segment = (version_id: string) => ({
      playlist_id: '45',
      version_id,
      clip_index: 1,
      start: 0,
      end: 12,
      name: `v${version_id}_recording_2026-12-23_101500_clip01`,
    });
    vi.spyOn(apiHandler, 'getSessionRecordings').mockResolvedValue([
      recording({ state: 'ready', segments: [segment('100'), segment('200')] }),
    ]);
    render(<RecordingStatus sessionId="s1" />);

    await userEvent.click(
      await screen.findByRole('button', { name: 'Recording: 2 clips ready' })
    );
    expect(await screen.findByRole('status')).toHaveTextContent(
      "each version's Recordings tab"
    );
    expect(
      screen.queryByRole('list', { name: 'Recording clips' })
    ).not.toBeInTheDocument();
  });

  it('offers a retry for a failed recording', async () => {
    vi.spyOn(apiHandler, 'getSessionRecordings').mockResolvedValue([
      recording({ state: 'failed', error: 'ffmpeg is not installed' }),
    ]);
    const retry = vi
      .spyOn(apiHandler, 'retryRecordingCut')
      .mockResolvedValue(recording({ state: 'segmenting' }));
    render(<RecordingStatus sessionId="s1" />);

    await userEvent.click(
      await screen.findByRole('button', { name: 'Recording: Recording failed' })
    );
    expect(await screen.findByRole('status')).toHaveTextContent(
      'ffmpeg is not installed'
    );
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(retry).toHaveBeenCalledWith('rec1');
  });

  it('is a short square button in the collapsed sidebar', async () => {
    vi.spyOn(apiHandler, 'getSessionRecordings').mockResolvedValue([]);
    render(<RecordingStatus sessionId="s1" collapsed />);
    expect(
      await screen.findByRole('button', { name: 'Recording: Not recording' })
    ).toHaveTextContent('Rec');
  });
});
