import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import userEvent from '@testing-library/user-event';
import type { RecordingSession } from '@dna/core';
import { render, screen, waitFor } from '../test/render';
import { RecordingStatus } from './RecordingStatus';
import { describeRecording } from './recordingText';
import { apiHandler } from '../api';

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
    vi.spyOn(apiHandler, 'getRecordingClipThumbnailUrl').mockImplementation(
      async (c) => `blob:${c.version_id}-${c.clip_index}`
    );
  });

  afterEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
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

  it('is a Recording button even before anything is recorded', async () => {
    vi.spyOn(apiHandler, 'getSessionRecordings').mockResolvedValue([]);
    render(<RecordingStatus sessionId="s1" />);

    const button = await screen.findByRole('button', {
      name: 'Recording: No recording yet',
    });
    expect(button).toHaveTextContent('Recording');
    await userEvent.click(button);
    expect(await screen.findByRole('status')).toHaveTextContent(
      'No recording yet'
    );
  });

  it('names the state of the latest recording on the button', async () => {
    vi.spyOn(apiHandler, 'getSessionRecordings').mockResolvedValue([
      recording({ _id: 'old', state: 'ready' }),
      recording({ _id: 'new', state: 'recording' }),
    ]);
    render(<RecordingStatus sessionId="s1" />);

    await userEvent.click(
      await screen.findByRole('button', { name: 'Recording: Recording' })
    );
    expect(await screen.findByRole('status')).toHaveTextContent(
      'Audio and video are being recorded from rv.'
    );
  });

  it('shows the clips of a ready recording when opened', async () => {
    const segment = (version_id: string, clip_index: number, name: string) => ({
      playlist_id: '45',
      version_id,
      clip_index,
      start: 0,
      end: 12,
      name,
    });
    vi.spyOn(apiHandler, 'getSessionRecordings').mockResolvedValue([
      recording({
        state: 'ready',
        segments: [
          segment('100', 1, 'sh010_v003_recording_2026-12-23_101500_clip01'),
          segment('200', 1, 'sh020_v001_recording_2026-12-23_101500_clip01'),
        ],
      }),
    ]);
    render(<RecordingStatus sessionId="s1" />);

    await userEvent.click(
      await screen.findByRole('button', { name: 'Recording: 2 clips ready' })
    );

    const clips = await screen.findByRole('list', { name: 'Recording clips' });
    expect(clips).toHaveTextContent('sh010_v003');
    expect(clips).toHaveTextContent('sh020_v001');
    await waitFor(() => expect(clips.querySelectorAll('img')).toHaveLength(2));
    expect(clips.querySelector('img')).toHaveAttribute('src', 'blob:100-1');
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
      await screen.findByRole('button', { name: 'Recording: No recording yet' })
    ).toHaveTextContent('Rec');
  });
});
