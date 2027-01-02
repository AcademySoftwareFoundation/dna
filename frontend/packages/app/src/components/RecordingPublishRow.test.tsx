import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import userEvent from '@testing-library/user-event';
import type { RecordingClip } from '@dna/core';
import { render, screen, waitFor } from '../test/render';
import { apiHandler } from '../api';
import { VersionRecordingRow } from './RecordingPublishRow';
import { formatClipDuration, unpublishedClips } from './recordingText';

function clip(overrides: Partial<RecordingClip> = {}): RecordingClip {
  return {
    recording_id: 'rec1',
    version_id: '100',
    name: 'shot010_v003_recording_2026-12-23_101500_clip01',
    clip_index: 1,
    duration: 65,
    published: false,
    ...overrides,
  };
}

describe('formatClipDuration', () => {
  it('formats minutes and seconds, and hours when needed', () => {
    expect(formatClipDuration(0)).toBe('0:00');
    expect(formatClipDuration(65.4)).toBe('1:05');
    expect(formatClipDuration(3725)).toBe('1:02:05');
    expect(formatClipDuration(-3)).toBe('0:00');
  });
});

describe('unpublishedClips', () => {
  it('keeps only clips that have not been published', () => {
    const fresh = clip({ clip_index: 2 });
    expect(unpublishedClips([clip({ published: true }), fresh])).toEqual([
      fresh,
    ]);
  });
});

describe('VersionRecordingRow', () => {
  beforeEach(() => {
    vi.spyOn(apiHandler, 'getRecordingClipThumbnailUrl').mockImplementation(
      async (c) => `blob:clip${c.clip_index}`
    );
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('shows a frame and length for each clip', async () => {
    const { container } = render(
      <VersionRecordingRow
        clips={[clip(), clip({ clip_index: 2, duration: 30, published: true })]}
        checked
        onCheckedChange={vi.fn()}
      />
    );
    await waitFor(() =>
      expect(container.querySelectorAll('img')).toHaveLength(2)
    );
    expect(container.querySelector('img')).toHaveAttribute('src', 'blob:clip1');
    expect(screen.getByLabelText('Clip 1')).toHaveTextContent('1:05');
    expect(
      screen.getByLabelText('Clip 2, already published')
    ).toHaveTextContent('0:30');
  });

  it('shows a plain tile when a clip has no thumbnail', async () => {
    const fetch = vi
      .spyOn(apiHandler, 'getRecordingClipThumbnailUrl')
      .mockRejectedValue(new Error('gone'));
    const { container } = render(
      <VersionRecordingRow clips={[clip()]} checked onCheckedChange={vi.fn()} />
    );
    await waitFor(() => expect(fetch).toHaveBeenCalled());
    expect(screen.getByLabelText('Clip 1')).toHaveTextContent('1:05');
    expect(container.querySelector('img')).toBeNull();
  });

  it('renders nothing for a version with no clips', () => {
    render(
      <VersionRecordingRow clips={[]} checked onCheckedChange={vi.fn()} />
    );
    expect(screen.queryByText('Recording')).not.toBeInTheDocument();
  });

  it('shows the count and length of unpublished clips and toggles', async () => {
    const onCheckedChange = vi.fn();
    render(
      <VersionRecordingRow
        clips={[
          clip(),
          clip({ clip_index: 2, duration: 30 }),
          clip({ clip_index: 3, published: true }),
        ]}
        checked
        onCheckedChange={onCheckedChange}
      />
    );
    expect(
      screen.getByText('2 clips, 1:35 (1 already published)')
    ).toBeInTheDocument();
    const box = screen.getByRole('checkbox', { name: 'Include recording' });
    expect(box).toBeChecked();
    await userEvent.click(box);
    expect(onCheckedChange).toHaveBeenCalledWith(false);
  });

  it('is unticked and disabled when every clip is already published', () => {
    render(
      <VersionRecordingRow
        clips={[clip({ published: true })]}
        checked
        onCheckedChange={vi.fn()}
      />
    );
    expect(screen.getByText('1 clip, already published')).toBeInTheDocument();
    const box = screen.getByRole('checkbox', { name: 'Include recording' });
    expect(box).not.toBeChecked();
    expect(box).toBeDisabled();
  });
});
