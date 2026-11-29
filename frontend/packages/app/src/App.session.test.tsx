import { afterEach, describe, expect, it, vi } from 'vitest';
import { QueryClient } from '@tanstack/react-query';
import { render } from './test/render';

const auth = vi.hoisted(() => ({
  user: null as { email: string } | null,
}));

vi.mock('./contexts', async () => {
  const actual =
    await vi.importActual<typeof import('./contexts')>('./contexts');
  return {
    ...actual,
    useAuth: () => ({ ...actual.useAuth(), user: auth.user }),
  };
});

import App from './App';

describe('App session changes', () => {
  afterEach(() => {
    auth.user = null;
    vi.restoreAllMocks();
  });

  it('keeps loaded data when a session is restored on page load', () => {
    const clear = vi.spyOn(QueryClient.prototype, 'clear');
    const { rerender } = render(<App />);
    auth.user = { email: 'artist@studio.com' };
    rerender(<App />);
    expect(clear).not.toHaveBeenCalled();
  });

  it('drops loaded data when the signed-in user signs out', () => {
    const clear = vi.spyOn(QueryClient.prototype, 'clear');
    auth.user = { email: 'artist@studio.com' };
    const { rerender } = render(<App />);
    auth.user = null;
    rerender(<App />);
    expect(clear).toHaveBeenCalled();
  });

  it('drops loaded data when a different user signs in', () => {
    const clear = vi.spyOn(QueryClient.prototype, 'clear');
    auth.user = { email: 'artist@studio.com' };
    const { rerender } = render(<App />);
    auth.user = { email: 'lead@studio.com' };
    rerender(<App />);
    expect(clear).toHaveBeenCalled();
  });
});
