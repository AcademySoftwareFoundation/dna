/**
 * @vitest-environment jsdom
 */
import { afterEach, describe, expect, it } from 'vitest';
import {
  clearAuthSession,
  readAuthSession,
  writeAuthSession,
} from './authSession';

const USER = { id: 'a@b.com', email: 'a@b.com', name: 'A', login: 'a' };

describe('authSession', () => {
  afterEach(() => {
    clearAuthSession();
    document.cookie = 'dna-auth-token=; Max-Age=0; Path=/';
  });

  it('writes and reads the session from localStorage', () => {
    writeAuthSession({ token: 'access-token', user: USER });

    expect(readAuthSession()).toEqual({ token: 'access-token', user: USER });
    expect(localStorage.getItem('dna-auth-token')).toBe('access-token');
  });

  it('keeps the token out of cookies', () => {
    writeAuthSession({ token: 'access-token', user: USER });

    expect(document.cookie).not.toContain('access-token');
  });

  it('ignores a session cookie planted by another site', () => {
    writeAuthSession({ token: 'access-token', user: USER });
    document.cookie = 'dna-auth-token=planted; Path=/';

    expect(readAuthSession()?.token).toBe('access-token');
  });

  it('clears the session and a refresh token left by older builds', () => {
    writeAuthSession({ token: 'access-token', user: USER });
    localStorage.setItem('dna-auth-refresh', 'left-by-old-build');

    clearAuthSession();

    expect(readAuthSession()).toBeNull();
    expect(localStorage.getItem('dna-auth-token')).toBeNull();
    expect(localStorage.getItem('dna-auth-refresh')).toBeNull();
  });
});
