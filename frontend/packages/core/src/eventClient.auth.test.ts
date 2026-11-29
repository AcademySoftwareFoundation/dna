import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { DNAEventClient } from './eventClient';

class FakeWebSocket {
  static instances: FakeWebSocket[] = [];
  url: string;
  sent: string[] = [];
  closed = false;
  onopen: (() => void) | null = null;
  onclose: ((event: { code: number; reason: string }) => void) | null = null;
  onerror: (() => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;

  constructor(url: string) {
    this.url = url;
    FakeWebSocket.instances.push(this);
  }

  send(data: string) {
    this.sent.push(data);
  }

  close() {
    this.closed = true;
    this.onclose?.({ code: 1000, reason: '' });
  }
}

describe('DNAEventClient authentication', () => {
  beforeEach(() => {
    FakeWebSocket.instances = [];
    vi.stubGlobal('WebSocket', FakeWebSocket);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('sends the token as the first message, never in the URL', () => {
    const client = new DNAEventClient({
      wsURL: 'ws://localhost:8000/ws',
      getAuthToken: () => 'secret-token',
    });
    client.connect();
    const socket = FakeWebSocket.instances[0];
    socket.onopen?.();

    expect(socket.url).toBe('ws://localhost:8000/ws');
    expect(JSON.parse(socket.sent[0])).toEqual({
      type: 'auth',
      token: 'secret-token',
    });
    client.disconnect();
  });

  it('sends nothing when no token getter is configured', () => {
    const client = new DNAEventClient({ wsURL: 'ws://localhost:8000/ws' });
    client.connect();
    FakeWebSocket.instances[0].onopen?.();
    expect(FakeWebSocket.instances[0].sent).toEqual([]);
    client.disconnect();
  });

  it('reconnect replaces the socket with one using the current token', () => {
    let token = 'first';
    const client = new DNAEventClient({
      wsURL: 'ws://localhost:8000/ws',
      getAuthToken: () => token,
      reconnectDelay: 10,
    });
    client.connect();
    const first = FakeWebSocket.instances[0];
    first.onopen?.();

    token = 'second';
    client.reconnect();

    expect(first.closed).toBe(true);
    expect(FakeWebSocket.instances).toHaveLength(2);
    const second = FakeWebSocket.instances[1];
    second.onopen?.();
    expect(JSON.parse(second.sent[0]).token).toBe('second');
    client.disconnect();
  });
});
