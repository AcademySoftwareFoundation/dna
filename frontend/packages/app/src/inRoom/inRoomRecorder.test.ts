import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { InRoomRecorder } from './inRoomRecorder';

const CHUNK_SAMPLES = 1600; // 100 ms at 16 kHz

class FakeSocket {
  static OPEN = 1;
  static instances: FakeSocket[] = [];
  readyState = 0;
  bufferedAmount = 0;
  binaryType = '';
  sent: (string | ArrayBuffer)[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((event: { data: unknown }) => void) | null = null;
  onclose: ((event: { code: number; reason: string }) => void) | null = null;

  constructor(public url: string) {
    FakeSocket.instances.push(this);
  }
  send(data: string | ArrayBuffer) {
    this.sent.push(data);
  }
  close() {
    this.readyState = 3;
  }

  // Test helpers: what the server or the network does.
  open() {
    this.readyState = 1;
    this.onopen?.();
  }
  message(data: object) {
    this.onmessage?.({ data: JSON.stringify(data) });
  }
  drop(code = 1006, reason = '') {
    this.readyState = 3;
    this.onclose?.({ code, reason });
  }
  get control(): Record<string, unknown>[] {
    return this.sent
      .filter((d): d is string => typeof d === 'string')
      .map((d) => JSON.parse(d));
  }
  get audio(): ArrayBuffer[] {
    return this.sent.filter((d): d is ArrayBuffer => typeof d !== 'string');
  }
}

let capturePort: { onmessage: ((e: { data: Float32Array }) => void) | null };
let trackStop: ReturnType<typeof vi.fn>;

class FakeAudioContext {
  sampleRate = 16000;
  destination = {};
  audioWorklet = { addModule: () => Promise.resolve() };
  resume = () => Promise.resolve();
  close = () => Promise.resolve();
  createMediaStreamSource = () => ({ connect: (node: unknown) => node });
  createGain = () => ({ gain: { value: 1 }, connect: (node: unknown) => node });
}

class FakeWorkletNode {
  port = capturePort;
  connect = (node: unknown) => node;
}

const OPTIONS = {
  sessionId: 's1',
  deviceId: null,
  language: 'en',
  maxSpeakers: 2,
  eventsWsUrl: 'ws://localhost:8000/ws',
  token: 't',
};

/** One 100 ms chunk whose first sample identifies it. */
function speak(marker: number) {
  const samples = new Float32Array(CHUNK_SAMPLES);
  samples[0] = marker;
  capturePort.onmessage?.({ data: samples });
}

const marker = (buffer: ArrayBuffer) => new Float32Array(buffer)[0];
const latest = () => FakeSocket.instances[FakeSocket.instances.length - 1];

async function startRecording(recorder: InRoomRecorder) {
  await recorder.start(OPTIONS);
  const socket = latest();
  socket.open();
  socket.message({ type: 'ready', recording_id: 'rec-1' });
  return socket;
}

describe('InRoomRecorder', () => {
  let recorder: InRoomRecorder;

  beforeEach(() => {
    vi.useFakeTimers();
    FakeSocket.instances = [];
    capturePort = { onmessage: null };
    trackStop = vi.fn();
    vi.stubGlobal('WebSocket', FakeSocket);
    vi.stubGlobal('AudioContext', FakeAudioContext);
    vi.stubGlobal('AudioWorkletNode', FakeWorkletNode);
    vi.stubGlobal('navigator', {
      mediaDevices: {
        getUserMedia: () =>
          Promise.resolve({
            getTracks: () => [{ stop: trackStop }],
            getAudioTracks: () => [{ addEventListener: () => undefined }],
          }),
      },
    });
    recorder = new InRoomRecorder();
  });

  afterEach(() => {
    recorder.stop();
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it('sends audio once the backend is ready', async () => {
    await recorder.start(OPTIONS);
    const socket = latest();
    socket.open();
    expect(socket.control[0]).toMatchObject({
      type: 'start',
      language: 'en',
      max_speakers: 2,
    });
    expect(socket.control[0]).not.toHaveProperty('resume');

    speak(1); // before ready: metered, not sent
    socket.message({ type: 'ready', recording_id: 'rec-1' });
    expect(recorder.getState().status).toBe('recording');
    speak(2);
    expect(socket.audio.map(marker)).toEqual([2]);
  });

  it('holds audio through a dropped connection and resumes the recording', async () => {
    const first = await startRecording(recorder);
    speak(1);
    first.drop();

    expect(recorder.getState()).toMatchObject({
      status: 'recording',
      connectionLost: true,
      error: null,
    });
    expect(trackStop).not.toHaveBeenCalled();
    speak(2);
    speak(3);

    vi.advanceTimersByTime(500);
    const second = latest();
    expect(second).not.toBe(first);
    second.open();
    expect(second.control[0]).toMatchObject({ type: 'start', resume: 'rec-1' });
    expect(second.audio).toEqual([]);

    const startedAt = recorder.getState().startedAt;
    second.message({ type: 'ready', recording_id: 'rec-1', resumed: true });
    expect(second.audio.map(marker)).toEqual([2, 3]);
    expect(recorder.getState()).toMatchObject({
      status: 'recording',
      connectionLost: false,
      startedAt,
    });
    speak(4);
    expect(second.audio.map(marker)).toEqual([2, 3, 4]);
  });

  it('keeps only the most recent 30 seconds while disconnected', async () => {
    const first = await startRecording(recorder);
    first.drop();
    for (let i = 1; i <= 305; i++) speak(i);
    vi.advanceTimersByTime(500);
    const second = latest();
    second.open();
    second.message({ type: 'ready', recording_id: 'rec-1', resumed: true });
    const sent = second.audio.map(marker);
    expect(sent).toHaveLength(300);
    expect(sent[0]).toBe(6);
    expect(sent[299]).toBe(305);
  });

  it('does not flood a socket that is behind', async () => {
    const socket = await startRecording(recorder);
    socket.bufferedAmount = 1024 * 1024;
    speak(1);
    speak(2);
    expect(socket.audio).toEqual([]);
    socket.bufferedAmount = 0;
    speak(3);
    expect(socket.audio.map(marker)).toEqual([1, 2, 3]);
  });

  it('retries with backoff and gives up after a minute', async () => {
    const first = await startRecording(recorder);
    first.drop();
    for (let elapsed = 0; elapsed < 61_000; elapsed += 500) {
      vi.advanceTimersByTime(500);
      const socket = latest();
      if (socket.readyState === 0) socket.drop();
    }
    expect(FakeSocket.instances.length).toBeGreaterThan(5);
    expect(recorder.getState()).toMatchObject({
      status: 'idle',
      connectionLost: false,
      error: 'Lost the connection to DNA. Recording has stopped.',
    });
    expect(trackStop).toHaveBeenCalled();

    const count = FakeSocket.instances.length;
    vi.advanceTimersByTime(30_000);
    expect(FakeSocket.instances).toHaveLength(count);
  });

  it('stops for good when the backend refuses the reconnect', async () => {
    const first = await startRecording(recorder);
    first.drop();
    vi.advanceTimersByTime(500);
    latest().drop(1008, 'unauthorized');
    expect(recorder.getState()).toMatchObject({
      status: 'idle',
      error: 'DNA refused the recording: unauthorized.',
    });
  });

  it('treats a connection that stops answering pings as dropped', async () => {
    const socket = await startRecording(recorder);
    vi.advanceTimersByTime(5_000);
    expect(socket.control[socket.control.length - 1]).toMatchObject({
      type: 'ping',
    });
    socket.message({ type: 'pong' });

    vi.advanceTimersByTime(5_000); // second ping, never answered
    expect(recorder.getState().connectionLost).toBe(false);
    vi.advanceTimersByTime(15_000);
    expect(recorder.getState().connectionLost).toBe(true);
    expect(socket.readyState).toBe(3);
  });

  it('keeps a connection that answers its pings', async () => {
    const socket = await startRecording(recorder);
    for (let i = 0; i < 12; i++) {
      vi.advanceTimersByTime(5_000);
      socket.message({ type: 'pong' });
    }
    expect(recorder.getState().connectionLost).toBe(false);
    expect(FakeSocket.instances).toHaveLength(1);
  });

  it('does not reconnect after Stop', async () => {
    const first = await startRecording(recorder);
    first.drop();
    recorder.stop();
    expect(recorder.getState().status).toBe('idle');
    vi.advanceTimersByTime(10_000);
    expect(FakeSocket.instances).toHaveLength(1);
  });

  it('sends what is queued, then stop, when the user stops', async () => {
    const socket = await startRecording(recorder);
    socket.bufferedAmount = 1024 * 1024;
    speak(1);
    socket.bufferedAmount = 0;
    recorder.stop();
    expect(socket.audio.map(marker)).toEqual([1]);
    expect(socket.control[socket.control.length - 1]).toEqual({ type: 'stop' });
  });

  it('fails a first connection that cannot be made, without retrying', async () => {
    await recorder.start(OPTIONS);
    latest().drop();
    expect(recorder.getState()).toMatchObject({
      status: 'idle',
      error: 'Could not connect to DNA.',
    });
    vi.advanceTimersByTime(10_000);
    expect(FakeSocket.instances).toHaveLength(1);
  });
});
