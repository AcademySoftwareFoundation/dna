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
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('renders nothing when recording is off', async () => {
    vi.spyOn(apiHandler, 'getRecordingConfig').mockResolvedValue(null);
    const list = vi.spyOn(apiHandler, 'getSessionRecordings');
    render(<RecordingStatus sessionId="s1" />);
    await waitFor(() =>
      expect(apiHandler.getRecordingConfig).toHaveBeenCalled()
    );
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
    expect(list).not.toHaveBeenCalled();
  });

  it('shows the state of the latest recording', async () => {
    vi.spyOn(apiHandler, 'getSessionRecordings').mockResolvedValue([
      recording({ _id: 'old', state: 'ready' }),
      recording({ _id: 'new', state: 'recording' }),
    ]);
    render(<RecordingStatus sessionId="s1" />);
    expect(await screen.findByText('Recording')).toBeInTheDocument();
    expect(
      screen.getByText('Audio and video are being recorded from rv.')
    ).toBeInTheDocument();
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
      await screen.findByRole('button', { name: 'Try again' })
    );
    expect(retry).toHaveBeenCalledWith('rec1');
  });
});
