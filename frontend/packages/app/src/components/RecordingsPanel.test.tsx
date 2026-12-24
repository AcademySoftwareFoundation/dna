import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import type { RecordingClip } from '@dna/core';
import { render, screen, waitFor } from '../test/render';
import { RecordingsPanel } from './RecordingsPanel';
import { apiHandler } from '../api';

function clip(overrides: Partial<RecordingClip> = {}): RecordingClip {
  return {
    recording_id: 'rec1',
    version_id: '100',
    name: 'sh010_v003_recording_2026-12-23_101500_clip01',
    clip_index: 1,
    duration: 30,
    published: false,
    ...overrides,
  };
}

describe('RecordingsPanel', () => {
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
  });

  afterEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  it('shows only the clips of the version being looked at', async () => {
    vi.spyOn(apiHandler, 'getPlaylistRecordingClips').mockResolvedValue([
      {
        version_id: '100',
        clips: [clip(), clip({ clip_index: 2, duration: 45, published: true })],
      },
      { version_id: '200', clips: [clip({ version_id: '200' })] },
    ]);
    render(<RecordingsPanel playlistId="45" versionId="100" />);

    const list = await screen.findByRole('list', { name: 'Recording clips' });
    expect(list.querySelectorAll('li')).toHaveLength(2);
    expect(screen.getByText(/2 clips, 1:15/)).toHaveTextContent('1 published');
    await waitFor(() => expect(list.querySelectorAll('img')).toHaveLength(2));
    expect(list.querySelector('img')).toHaveAttribute('src', 'blob:100-1');
  });

  it('says so when the version has no recordings', async () => {
    vi.spyOn(apiHandler, 'getPlaylistRecordingClips').mockResolvedValue([
      { version_id: '200', clips: [clip({ version_id: '200' })] },
    ]);
    render(<RecordingsPanel playlistId="45" versionId="100" />);

    expect(
      await screen.findByText(/No recordings of this version yet/)
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('list', { name: 'Recording clips' })
    ).not.toBeInTheDocument();
  });
});
