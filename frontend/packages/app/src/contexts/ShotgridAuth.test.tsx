import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import userEvent from '@testing-library/user-event';
import { act, render, screen, waitFor } from '@testing-library/react';

const api = vi.hoisted(() => ({
  setUser: vi.fn(),
  setAuthRefreshHandler: vi.fn(),
  login: vi.fn(),
  logout: vi.fn(),
  refreshAuth: vi.fn(),
}));

vi.mock('../api', () => ({ apiHandler: api }));

import { AuthProvider, useAuth } from './AuthContext';

const SESSION = {
  token: 'access-1',
  expires_in: 600,
  principal: {
    email: 'artist@studio.com',
    login: 'artist',
    provider: 'shotgrid',
    name: 'Artist',
  },
};

function Probe() {
  const {
    isAuthenticated,
    isLoading,
    user,
    token,
    signInWithPassword,
    signOut,
  } = useAuth();
  return (
    <div>
      <span data-testid="state">
        {isLoading ? 'loading' : isAuthenticated ? `in:${user?.email}` : 'out'}
      </span>
      <span data-testid="token">{token ?? ''}</span>
      <button onClick={() => void signInWithPassword('artist', 'secret')}>
        sign in
      </button>
      <button onClick={signOut}>sign out</button>
    </div>
  );
}

function renderProvider() {
  return render(
    <AuthProvider>
      <Probe />
    </AuthProvider>
  );
}

function storedCredentials(): string {
  return (
    Object.keys(localStorage).join(',') +
    '|' +
    Object.keys(sessionStorage).join(',') +
    '|' +
    document.cookie
  );
}

describe('ShotGrid auth provider', () => {
  beforeEach(() => {
    vi.stubEnv('VITE_AUTH_PROVIDER', 'shotgrid');
    localStorage.clear();
    sessionStorage.clear();
    api.refreshAuth.mockReset();
    api.logout.mockResolvedValue(undefined);
  });

  afterEach(() => {
    vi.unstubAllEnvs();
    vi.clearAllMocks();
    vi.useRealTimers();
  });

  it('restores the session from the refresh cookie on load', async () => {
    api.refreshAuth.mockResolvedValue(SESSION);
    renderProvider();
    expect(screen.getByTestId('state')).toHaveTextContent('loading');
    await waitFor(() =>
      expect(screen.getByTestId('state')).toHaveTextContent(
        'in:artist@studio.com'
      )
    );
    expect(api.setUser).toHaveBeenLastCalledWith(
      expect.objectContaining({ email: 'artist@studio.com', token: 'access-1' })
    );
  });

  it('shows the signed-out state when there is no session cookie', async () => {
    api.refreshAuth.mockRejectedValue({ response: { status: 403 } });
    renderProvider();
    await waitFor(() =>
      expect(screen.getByTestId('state')).toHaveTextContent('out')
    );
  });

  it('keeps tokens out of storage and script-readable cookies', async () => {
    localStorage.setItem('dna-auth-refresh', 'left-by-old-build');
    // Not a 401, so no delayed retry outlives this test.
    api.refreshAuth.mockRejectedValue({ response: { status: 403 } });
    api.login.mockResolvedValue(SESSION);
    renderProvider();
    await userEvent.click(screen.getByText('sign in'));
    await waitFor(() =>
      expect(screen.getByTestId('token')).toHaveTextContent('access-1')
    );
    expect(storedCredentials()).not.toMatch(/access-1|refresh|dna-auth/);
  });

  it('retries a refresh once when another tab rotated the cookie first', async () => {
    api.refreshAuth
      .mockRejectedValueOnce({ response: { status: 401 } })
      .mockResolvedValueOnce(SESSION);
    renderProvider();
    await waitFor(
      () =>
        expect(screen.getByTestId('state')).toHaveTextContent(
          'in:artist@studio.com'
        ),
      { timeout: 3000 }
    );
    expect(api.refreshAuth).toHaveBeenCalledTimes(2);
  });

  it('signs out when the 401 refresh handler cannot renew the session', async () => {
    api.refreshAuth.mockResolvedValueOnce(SESSION);
    renderProvider();
    await waitFor(() =>
      expect(screen.getByTestId('state')).toHaveTextContent('in:')
    );
    const handler = api.setAuthRefreshHandler.mock.calls
      .map((call) => call[0])
      .filter(Boolean)
      .pop() as () => Promise<string | null>;

    // 403: the session was refused (401 would first retry once).
    api.refreshAuth.mockRejectedValue({ response: { status: 403 } });
    await expect(handler()).resolves.toBeNull();
    await waitFor(() =>
      expect(screen.getByTestId('state')).toHaveTextContent('out')
    );
  });

  it('stays signed in when a refresh fails because the backend is down', async () => {
    api.refreshAuth.mockResolvedValueOnce(SESSION);
    renderProvider();
    await waitFor(() =>
      expect(screen.getByTestId('state')).toHaveTextContent('in:')
    );
    const handler = api.setAuthRefreshHandler.mock.calls
      .map((call) => call[0])
      .filter(Boolean)
      .pop() as () => Promise<string | null>;

    // act() lets any state change from the handler render before asserting.
    api.refreshAuth.mockRejectedValue({ response: { status: 503 } });
    await act(async () => {
      await expect(handler()).resolves.toBeNull();
    });
    expect(screen.getByTestId('state')).toHaveTextContent('in:');

    api.refreshAuth.mockRejectedValue(new Error('Network Error'));
    await act(async () => {
      await expect(handler()).resolves.toBeNull();
    });
    expect(screen.getByTestId('state')).toHaveTextContent('in:');
  });

  it('signs out when another tab signs out', async () => {
    api.refreshAuth.mockResolvedValue(SESSION);
    renderProvider();
    await waitFor(() =>
      expect(screen.getByTestId('state')).toHaveTextContent('in:')
    );
    const otherTab = new BroadcastChannel('dna-auth');
    otherTab.postMessage('signed-out');
    otherTab.close();
    await waitFor(() =>
      expect(screen.getByTestId('state')).toHaveTextContent('out')
    );
  });

  it('tells other tabs when this tab signs out', async () => {
    api.refreshAuth.mockResolvedValue(SESSION);
    const otherTab = new BroadcastChannel('dna-auth');
    const received: unknown[] = [];
    otherTab.onmessage = (event) => received.push(event.data);
    renderProvider();
    await waitFor(() =>
      expect(screen.getByTestId('state')).toHaveTextContent('in:')
    );
    await userEvent.click(screen.getByText('sign out'));
    await waitFor(() => expect(received).toEqual(['signed-out']));
    otherTab.close();
  });

  it('clears the cookie on sign-out', async () => {
    api.refreshAuth.mockResolvedValue(SESSION);
    renderProvider();
    await waitFor(() =>
      expect(screen.getByTestId('state')).toHaveTextContent('in:')
    );
    await userEvent.click(screen.getByText('sign out'));
    expect(api.logout).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId('state')).toHaveTextContent('out');
  });
});
