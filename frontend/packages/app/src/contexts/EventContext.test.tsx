import { afterEach, describe, expect, it, vi } from 'vitest';
import { render } from '@testing-library/react';

const client = vi.hoisted(() => ({
  reconnect: vi.fn(),
  disconnect: vi.fn(),
  subscribe: vi.fn(),
  onConnectionStateChange: vi.fn(() => () => {}),
}));
const auth = vi.hoisted(() => ({
  value: null as { user: { email: string } | null } | null,
}));

vi.mock('@dna/core', async () => {
  const actual = await vi.importActual<typeof import('@dna/core')>('@dna/core');
  return {
    ...actual,
    createEventClient: () => client,
    setDefaultEventClient: vi.fn(),
  };
});
vi.mock('./AuthContext', () => ({ useOptionalAuth: () => auth.value }));

import { EventProvider } from './EventContext';

describe('EventProvider connection', () => {
  afterEach(() => {
    vi.clearAllMocks();
    auth.value = null;
  });

  it('stays disconnected while nobody is signed in', () => {
    auth.value = { user: null };
    render(<EventProvider>x</EventProvider>);
    expect(client.reconnect).not.toHaveBeenCalled();
  });

  it('connects on sign-in and disconnects on sign-out', () => {
    auth.value = { user: null };
    const { rerender } = render(<EventProvider>x</EventProvider>);

    auth.value = { user: { email: 'artist@studio.com' } };
    rerender(<EventProvider>x</EventProvider>);
    expect(client.reconnect).toHaveBeenCalledTimes(1);

    client.disconnect.mockClear();
    auth.value = { user: null };
    rerender(<EventProvider>x</EventProvider>);
    expect(client.disconnect).toHaveBeenCalledTimes(1);
  });

  it('reconnects when a different user signs in', () => {
    auth.value = { user: { email: 'artist@studio.com' } };
    const { rerender } = render(<EventProvider>x</EventProvider>);
    auth.value = { user: { email: 'lead@studio.com' } };
    rerender(<EventProvider>x</EventProvider>);
    expect(client.reconnect).toHaveBeenCalledTimes(2);
  });

  it('connects at mount when there is no sign-in context', () => {
    render(<EventProvider>x</EventProvider>);
    expect(client.reconnect).toHaveBeenCalledTimes(1);
  });
});
