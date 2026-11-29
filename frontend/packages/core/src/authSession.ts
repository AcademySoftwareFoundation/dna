/**
 * Session storage for the Google and no-auth sign-in modes, which keep the
 * session in localStorage as DNA always has.
 *
 * ShotGrid sign-in does not store its session here: the access token stays in
 * memory and the refresh token in an HttpOnly cookie. It only calls
 * `clearAuthSession` to remove what older builds stored.
 *
 * The session is deliberately not mirrored into cookies. A cookie readable by
 * scripts would add nothing over localStorage, would be sent with every
 * request to any port on the same host, and could be planted by a sibling
 * subdomain.
 */
export const AUTH_TOKEN_STORAGE_KEY = 'dna-auth-token';
export const AUTH_USER_STORAGE_KEY = 'dna-auth-user';
// Written by builds that kept the ShotGrid refresh token in localStorage.
const LEGACY_REFRESH_STORAGE_KEY = 'dna-auth-refresh';

export interface AuthSessionUser {
  id: string;
  email: string;
  name?: string;
  picture?: string;
  login?: string;
}

export interface StoredAuthSession {
  token: string;
  user: AuthSessionUser;
}

function storageGet(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function storageSet(key: string, value: string): void {
  try {
    localStorage.setItem(key, value);
  } catch {
    // Storage full or unavailable: the session lasts until the page closes.
  }
}

function storageRemove(key: string): void {
  try {
    localStorage.removeItem(key);
  } catch {
    // Storage unavailable: there is nothing to remove.
  }
}

export function readAuthSession(): StoredAuthSession | null {
  const token = storageGet(AUTH_TOKEN_STORAGE_KEY);
  const userRaw = storageGet(AUTH_USER_STORAGE_KEY);
  if (!token || !userRaw) return null;
  try {
    const user = JSON.parse(userRaw) as AuthSessionUser;
    return user?.email ? { token, user } : null;
  } catch {
    return null;
  }
}

export function writeAuthSession(session: StoredAuthSession): void {
  storageSet(AUTH_TOKEN_STORAGE_KEY, session.token);
  storageSet(AUTH_USER_STORAGE_KEY, JSON.stringify(session.user));
}

export function clearAuthSession(): void {
  storageRemove(AUTH_TOKEN_STORAGE_KEY);
  storageRemove(AUTH_USER_STORAGE_KEY);
  storageRemove(LEGACY_REFRESH_STORAGE_KEY);
}
