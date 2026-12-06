import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '../test/render';

const PROJECT = { id: '85', name: 'Project X', type: 'Project' };
const OTHER_PROJECT = { id: '86', name: 'Project Y', type: 'Project' };
const PLAYLISTS = [
  { id: '7', code: 'Dailies 7', type: 'Playlist' },
  { id: '9', code: 'Dailies 9', type: 'Playlist' },
];

const state = vi.hoisted(() => ({
  isAuthenticated: true,
  isAuthLoading: false,
  playlists: undefined as unknown[] | undefined,
}));

vi.mock('../api', async () => {
  const actual = await vi.importActual<typeof import('../api')>('../api');
  return {
    ...actual,
    useGetProjectsForUser: () => ({
      data: [PROJECT],
      isLoading: false,
      isError: false,
      error: null,
    }),
    useGetPlaylistsForProject: () => ({
      data: state.playlists,
      isLoading: state.playlists === undefined,
      isError: false,
      error: null,
    }),
  };
});

vi.mock('../contexts', async () => {
  const actual =
    await vi.importActual<typeof import('../contexts')>('../contexts');
  return {
    ...actual,
    useAuth: () => ({
      ...actual.useAuth(),
      isAuthenticated: state.isAuthenticated,
      isLoading: state.isAuthLoading,
      user: state.isAuthenticated
        ? { id: 'artist@studio.com', email: 'artist@studio.com' }
        : null,
      signOut: vi.fn(),
    }),
  };
});

import {
  ProjectSelector,
  STORAGE_KEYS,
  saveSelectedPlaylist,
} from './ProjectSelector';

describe('ProjectSelector remembered playlist', () => {
  beforeEach(() => {
    state.isAuthenticated = true;
    state.isAuthLoading = false;
    state.playlists = PLAYLISTS;
    localStorage.clear();
    sessionStorage.clear();
    localStorage.setItem(STORAGE_KEYS.PROJECT, JSON.stringify(PROJECT));
  });

  it('reopens the remembered playlist after a reload', async () => {
    saveSelectedPlaylist('artist@studio.com', '85', '9');
    const onSelectionComplete = vi.fn();
    render(<ProjectSelector onSelectionComplete={onSelectionComplete} />);
    await waitFor(() =>
      expect(onSelectionComplete).toHaveBeenCalledWith(
        PROJECT,
        PLAYLISTS[1],
        'artist@studio.com'
      )
    );
  });

  it('does not reopen a playlist remembered for another user', async () => {
    saveSelectedPlaylist('lead@studio.com', '85', '9');
    const onSelectionComplete = vi.fn();
    render(<ProjectSelector onSelectionComplete={onSelectionComplete} />);
    expect(await screen.findByText(/Select a playlist/i)).toBeInTheDocument();
    expect(onSelectionComplete).not.toHaveBeenCalled();
  });

  it('forgets a remembered playlist the user can no longer see', async () => {
    saveSelectedPlaylist('artist@studio.com', '85', '404');
    const onSelectionComplete = vi.fn();
    render(<ProjectSelector onSelectionComplete={onSelectionComplete} />);
    expect(await screen.findByText(/Select a playlist/i)).toBeInTheDocument();
    expect(onSelectionComplete).not.toHaveBeenCalled();
    expect(localStorage.getItem(STORAGE_KEYS.PLAYLIST)).toBeNull();
  });

  it('forgets the remembered playlist when the project is changed', async () => {
    saveSelectedPlaylist('artist@studio.com', '85', '404');
    render(<ProjectSelector onSelectionComplete={vi.fn()} />);
    (await screen.findByRole('button', { name: 'Change' })).click();
    await waitFor(() =>
      expect(localStorage.getItem(STORAGE_KEYS.PLAYLIST)).toBeNull()
    );
    expect(localStorage.getItem(STORAGE_KEYS.PROJECT)).toBeNull();
    expect(sessionStorage.getItem(STORAGE_KEYS.PLAYLIST)).toBeNull();
    expect(sessionStorage.getItem(STORAGE_KEYS.PROJECT)).toBeNull();
  });
});

describe('ProjectSelector with several tabs open', () => {
  // sessionStorage is this tab's; localStorage is shared with other tabs.
  const rememberInOtherTab = (project: object, playlistId: string) => {
    localStorage.setItem(STORAGE_KEYS.PROJECT, JSON.stringify(project));
    localStorage.setItem(
      STORAGE_KEYS.PLAYLIST,
      JSON.stringify({
        userEmail: 'artist@studio.com',
        projectId: (project as { id: string }).id,
        playlistId,
      })
    );
  };

  beforeEach(() => {
    state.isAuthenticated = true;
    state.isAuthLoading = false;
    state.playlists = PLAYLISTS;
    localStorage.clear();
    sessionStorage.clear();
  });

  it('reopens the playlist chosen in this tab, not the one chosen last elsewhere', async () => {
    saveSelectedPlaylist('artist@studio.com', '85', '7');
    sessionStorage.setItem(STORAGE_KEYS.PROJECT, JSON.stringify(PROJECT));
    rememberInOtherTab(PROJECT, '9');

    const onSelectionComplete = vi.fn();
    render(<ProjectSelector onSelectionComplete={onSelectionComplete} />);

    await waitFor(() =>
      expect(onSelectionComplete).toHaveBeenCalledWith(
        PROJECT,
        PLAYLISTS[0],
        'artist@studio.com'
      )
    );
  });

  it('reopens the project chosen in this tab when another tab moved on', async () => {
    sessionStorage.setItem(STORAGE_KEYS.PROJECT, JSON.stringify(OTHER_PROJECT));
    sessionStorage.setItem(
      STORAGE_KEYS.PLAYLIST,
      JSON.stringify({
        userEmail: 'artist@studio.com',
        projectId: '86',
        playlistId: '7',
      })
    );
    rememberInOtherTab(PROJECT, '9');

    const onSelectionComplete = vi.fn();
    render(<ProjectSelector onSelectionComplete={onSelectionComplete} />);

    await waitFor(() =>
      expect(onSelectionComplete).toHaveBeenCalledWith(
        OTHER_PROJECT,
        PLAYLISTS[0],
        'artist@studio.com'
      )
    );
  });

  it('starts a new tab from the latest choice made in any tab', async () => {
    rememberInOtherTab(PROJECT, '9');

    const onSelectionComplete = vi.fn();
    render(<ProjectSelector onSelectionComplete={onSelectionComplete} />);

    await waitFor(() =>
      expect(onSelectionComplete).toHaveBeenCalledWith(
        PROJECT,
        PLAYLISTS[1],
        'artist@studio.com'
      )
    );
  });

  it('remembers a choice for this tab and for new tabs', () => {
    saveSelectedPlaylist('artist@studio.com', '85', '7');
    const expected = JSON.stringify({
      userEmail: 'artist@studio.com',
      projectId: '85',
      playlistId: '7',
    });
    expect(sessionStorage.getItem(STORAGE_KEYS.PLAYLIST)).toBe(expected);
    expect(localStorage.getItem(STORAGE_KEYS.PLAYLIST)).toBe(expected);
  });
});

describe('ProjectSelector on page load', () => {
  beforeEach(() => {
    state.isAuthenticated = true;
    state.isAuthLoading = false;
    state.playlists = PLAYLISTS;
    localStorage.clear();
    sessionStorage.clear();
    localStorage.setItem(STORAGE_KEYS.PROJECT, JSON.stringify(PROJECT));
  });

  it('shows the loader, not the sign-in form, while a session restores', () => {
    state.isAuthenticated = false;
    state.isAuthLoading = true;
    render(<ProjectSelector onSelectionComplete={vi.fn()} />);
    expect(screen.getByText('Loading...')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /sign in/i })).toBeNull();
  });

  it('shows the sign-in form once no session could be restored', () => {
    state.isAuthenticated = false;
    state.isAuthLoading = true;
    const { rerender } = render(
      <ProjectSelector onSelectionComplete={vi.fn()} />
    );
    state.isAuthLoading = false;
    rerender(<ProjectSelector onSelectionComplete={vi.fn()} />);
    expect(screen.queryByText('Loading...')).toBeNull();
  });

  it('keeps the sign-in form up while a login attempt is in flight', () => {
    state.isAuthenticated = false;
    const { rerender } = render(
      <ProjectSelector onSelectionComplete={vi.fn()} />
    );
    state.isAuthLoading = true;
    rerender(<ProjectSelector onSelectionComplete={vi.fn()} />);
    expect(screen.queryByText('Loading...')).toBeNull();
  });

  it('shows the loader, not the chooser, while a saved playlist reopens', () => {
    state.playlists = undefined;
    saveSelectedPlaylist('artist@studio.com', '85', '9');
    render(<ProjectSelector onSelectionComplete={vi.fn()} />);
    expect(screen.getByText('Loading...')).toBeInTheDocument();
    expect(screen.queryByText(/Select a playlist/i)).toBeNull();
  });

  it('starts at the project chooser after a fresh sign-in', async () => {
    saveSelectedPlaylist('artist@studio.com', '85', '9');
    state.isAuthenticated = false;
    const onSelectionComplete = vi.fn();
    const { rerender } = render(
      <ProjectSelector onSelectionComplete={onSelectionComplete} />
    );

    state.isAuthenticated = true;
    rerender(<ProjectSelector onSelectionComplete={onSelectionComplete} />);

    expect(await screen.findByText(/Select a project/i)).toBeInTheDocument();
    expect(onSelectionComplete).not.toHaveBeenCalled();
    expect(localStorage.getItem(STORAGE_KEYS.PROJECT)).toBeNull();
    expect(localStorage.getItem(STORAGE_KEYS.PLAYLIST)).toBeNull();
  });

  it('keeps its place when the session is restored on reload', async () => {
    saveSelectedPlaylist('artist@studio.com', '85', '9');
    state.isAuthenticated = false;
    state.isAuthLoading = true;
    const onSelectionComplete = vi.fn();
    const { rerender } = render(
      <ProjectSelector onSelectionComplete={onSelectionComplete} />
    );

    state.isAuthenticated = true;
    state.isAuthLoading = false;
    rerender(<ProjectSelector onSelectionComplete={onSelectionComplete} />);

    await waitFor(() =>
      expect(onSelectionComplete).toHaveBeenCalledWith(
        PROJECT,
        PLAYLISTS[1],
        'artist@studio.com'
      )
    );
  });

  it('shows the chooser while playlists load when nothing was saved', () => {
    state.playlists = undefined;
    render(<ProjectSelector onSelectionComplete={vi.fn()} />);
    expect(screen.queryByText('Loading...')).toBeNull();
    expect(screen.getByRole('button', { name: 'Change' })).toBeInTheDocument();
  });
});
