import { describe, it, expect, vi, beforeEach } from 'vitest';
import type { StoredSegment } from '@dna/core';
import { render, screen, fireEvent } from '../test/render';
import { TranscriptPanel } from './TranscriptPanel';

const editSegment = vi.fn().mockResolvedValue(undefined);
const revertSegment = vi.fn().mockResolvedValue(undefined);
const renameSpeaker = vi.fn().mockResolvedValue(undefined);
let segments: StoredSegment[] = [];

vi.mock('../hooks', () => ({
  useSegments: () => ({
    segments,
    isLoading: false,
    isError: false,
    error: null,
    editSegment,
    revertSegment,
    renameSpeaker,
  }),
}));

vi.mock('../hooks/useDNAEvents', () => ({
  useConnectionStatus: () => ({ isConnected: true, connectionError: null }),
}));

function seg(overrides: Partial<StoredSegment> = {}): StoredSegment {
  return {
    id: '1',
    segment_id: 'a:1',
    playlist_id: '42',
    version_id: '7',
    text: 'hello wurld',
    speaker: 'Speaker 1',
    completed: true,
    absolute_start_time: '2026-11-29T12:00:00Z',
    absolute_end_time: '2026-11-29T12:00:01Z',
    created_at: '2026-11-29T12:00:01Z',
    updated_at: '2026-11-29T12:00:01Z',
    ...overrides,
  };
}

function renderPanel() {
  return render(<TranscriptPanel playlistId="42" versionId="7" />);
}

describe('TranscriptPanel edit mode', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    segments = [seg()];
  });

  it('is read-only until Edit is clicked', () => {
    renderPanel();
    expect(screen.queryByLabelText('Transcript text')).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /edit/i }));

    expect(screen.getByLabelText('Transcript text')).toHaveValue('hello wurld');
    expect(screen.getByLabelText('Speaker')).toHaveValue('Speaker 1');
    expect(screen.getByRole('button', { name: /done/i })).toBeInTheDocument();
  });

  it('saves changed text on blur', () => {
    renderPanel();
    fireEvent.click(screen.getByRole('button', { name: /edit/i }));
    const text = screen.getByLabelText('Transcript text');

    fireEvent.change(text, { target: { value: 'hello world ' } });
    fireEvent.blur(text);

    expect(editSegment).toHaveBeenCalledWith('a:1', { text: 'hello world' });
  });

  it('saves a changed speaker on blur', () => {
    renderPanel();
    fireEvent.click(screen.getByRole('button', { name: /edit/i }));
    const speaker = screen.getByLabelText('Speaker');

    fireEvent.change(speaker, { target: { value: 'Alex' } });
    fireEvent.blur(speaker);

    expect(editSegment).toHaveBeenCalledWith('a:1', { speaker: 'Alex' });
  });

  it('offers the other speakers in the transcript as one-click choices', () => {
    segments = [
      seg(),
      seg({ id: '2', segment_id: 'a:2', speaker: 'Speaker 4' }),
      seg({ id: '3', segment_id: 'a:3', speaker: 'Speaker 2' }),
    ];
    renderPanel();
    fireEvent.click(screen.getByRole('button', { name: /edit/i }));

    const menus = screen.getAllByRole('button', {
      name: 'Choose another speaker',
    });
    fireEvent.keyDown(menus[1], { key: 'Enter' });
    const choices = screen.getAllByRole('menuitem').map((el) => el.textContent);
    expect(choices).toEqual(['Speaker 1', 'Speaker 2']);

    fireEvent.click(screen.getByRole('menuitem', { name: 'Speaker 1' }));
    expect(editSegment).toHaveBeenCalledWith('a:2', { speaker: 'Speaker 1' });
  });

  it('offers no speaker choices when there is only one speaker', () => {
    renderPanel();
    fireEvent.click(screen.getByRole('button', { name: /edit/i }));
    expect(
      screen.queryByRole('button', { name: 'Choose another speaker' })
    ).not.toBeInTheDocument();
  });

  it('does not save unchanged or emptied text', () => {
    renderPanel();
    fireEvent.click(screen.getByRole('button', { name: /edit/i }));
    const text = screen.getByLabelText('Transcript text');

    fireEvent.blur(text);
    fireEvent.change(text, { target: { value: '   ' } });
    fireEvent.blur(text);

    expect(editSegment).not.toHaveBeenCalled();
    expect(text).toHaveValue('hello wurld');
  });

  it('discards the in-progress change on Escape', () => {
    renderPanel();
    fireEvent.click(screen.getByRole('button', { name: /edit/i }));
    const text = screen.getByLabelText('Transcript text');

    fireEvent.change(text, { target: { value: 'something else' } });
    fireEvent.keyDown(text, { key: 'Escape' });
    fireEvent.blur(text);

    expect(editSegment).not.toHaveBeenCalled();
  });

  it('does not make pending segments editable', () => {
    segments = [seg({ completed: false })];
    renderPanel();
    fireEvent.click(screen.getByRole('button', { name: /edit/i }));

    expect(screen.queryByLabelText('Transcript text')).not.toBeInTheDocument();
  });

  it('marks edited segments and reverts them', () => {
    segments = [
      seg({
        text: 'hello world',
        original: { text: 'hello wurld', speaker: 'Speaker 1' },
        edited_at: '2026-11-29T12:05:00Z',
        edited_by: 'sam@example.com',
      }),
    ];
    renderPanel();
    expect(screen.getByText('(edited)')).toHaveAttribute(
      'title',
      'Original — Speaker 1: hello wurld'
    );

    fireEvent.click(screen.getByRole('button', { name: /edit/i }));
    fireEvent.click(screen.getByRole('button', { name: /revert/i }));

    expect(revertSegment).toHaveBeenCalledWith('a:1');
  });

  it('offers Apply to all once a speaker was changed by hand', () => {
    segments = [
      seg({
        speaker: 'Cameron',
        original: { text: 'hello wurld', speaker: 'Speaker 1' },
        edited_at: '2026-11-29T12:05:00Z',
      }),
    ];
    renderPanel();
    fireEvent.click(screen.getByRole('button', { name: /edit/i }));

    fireEvent.click(screen.getByRole('button', { name: /apply to all/i }));

    expect(renameSpeaker).toHaveBeenCalledWith('Speaker 1', 'Cameron');
    expect(
      screen.queryByRole('button', { name: /revert all/i })
    ).not.toBeInTheDocument();
  });

  it('offers Revert all on a rule-renamed segment', () => {
    segments = [
      seg({
        speaker: 'Cameron',
        original: { text: 'hello wurld', speaker: 'Speaker 1' },
        edited_at: '2026-11-29T12:05:00Z',
        speaker_source: 'rule',
      }),
    ];
    renderPanel();
    fireEvent.click(screen.getByRole('button', { name: /edit/i }));

    expect(
      screen.queryByRole('button', { name: /apply to all/i })
    ).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /revert all/i }));

    expect(renameSpeaker).toHaveBeenCalledWith('Speaker 1', 'Speaker 1');
  });

  it('offers no Apply to all for a text-only edit', () => {
    segments = [
      seg({
        text: 'hello world',
        original: { text: 'hello wurld', speaker: 'Speaker 1' },
        edited_at: '2026-11-29T12:05:00Z',
      }),
    ];
    renderPanel();
    fireEvent.click(screen.getByRole('button', { name: /edit/i }));

    expect(
      screen.queryByRole('button', { name: /apply to all/i })
    ).not.toBeInTheDocument();
  });

  it('offers no Revert on unedited segments', () => {
    renderPanel();
    fireEvent.click(screen.getByRole('button', { name: /edit/i }));

    expect(
      screen.queryByRole('button', { name: /revert/i })
    ).not.toBeInTheDocument();
  });
});
