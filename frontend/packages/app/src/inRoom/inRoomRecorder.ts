import {
  IN_ROOM_SAMPLE_RATE,
  PcmChunker,
  PcmResampler,
  inRoomAudioWsUrl,
  peakLevel,
} from '@dna/core';

export type InRoomStatus = 'idle' | 'starting' | 'recording';

export interface InRoomState {
  status: InRoomStatus;
  /** Session being recorded; null when idle. */
  sessionId: string | null;
  /** Why the last recording ended or failed to start, if it was not a Stop. */
  error: string | null;
  /** `Date.now()` when recording became live, for the elapsed timer. */
  startedAt: number | null;
  /** True after `SILENCE_WARNING_MS` with nothing audible. */
  silent: boolean;
  /** True while the backend is re-establishing its transcriber connection. */
  reconnecting: boolean;
  /**
   * True while the browser has lost its connection to DNA and is trying to
   * get it back. The microphone stays open and audio is held meanwhile.
   */
  connectionLost: boolean;
}

export interface InRoomStartOptions {
  sessionId: string;
  /** `MediaDeviceInfo.deviceId`, or null for the system default input. */
  deviceId: string | null;
  /** ISO 639-1 code, or '' to auto-detect. */
  language: string;
  /**
   * How many people are speaking, or null when not known. Stops the
   * transcriber inventing extra speakers.
   */
  maxSpeakers?: number | null;
  /** The events socket URL (`VITE_WS_URL`); the audio socket sits beside it. */
  eventsWsUrl: string;
  token: string | null;
}

// The capture worklet is served as a static file from `public/`. Worklet
// modules load by URL outside the bundle, and importing one as a bundled asset
// gets a file this small inlined as a data: URL, which not every browser (or
// a strict CSP) accepts for a worklet.
const WORKLET_URL = `${import.meta.env.BASE_URL}dna-pcm-capture.worklet.js`;

const IDLE: InRoomState = {
  status: 'idle',
  sessionId: null,
  error: null,
  startedAt: null,
  silent: false,
  reconnecting: false,
  connectionLost: false,
};

const SILENCE_WARNING_MS = 30_000;
// About -46 dBFS. Room tone on an open mic sits below this; speech at a
// table does not.
const SILENCE_PEAK = 0.005;
// Stop queueing audio if the socket cannot keep up, rather than growing the
// browser's send buffer without bound (about 8 s of audio).
const MAX_BUFFERED_BYTES = 512 * 1024;
// 100 ms chunks, so about 30 s of audio held in memory while the connection
// to DNA is down or slow. Beyond that the oldest audio is dropped.
const MAX_QUEUED_CHUNKS = 300;
// After a dropped connection, keep trying for this long before giving up.
// Shorter than the backend holds the recording for, so a browser that gets
// back in time always finds it.
const RECONNECT_GIVE_UP_MS = 60_000;
const RECONNECT_DELAYS_MS = [500, 1000, 2000, 4000];
// A dead connection (Wi-Fi gone) can take the browser minutes to notice on
// its own, so the recorder pings and treats a missing reply as a drop.
const HEARTBEAT_MS = 5_000;
const HEARTBEAT_TIMEOUT_MS = 15_000;

function describeMicError(err: unknown): string {
  const name = err instanceof DOMException ? err.name : '';
  if (name === 'NotAllowedError' || name === 'SecurityError') {
    return 'Microphone access is blocked. Allow it for this site in your browser settings.';
  }
  if (name === 'NotFoundError' || name === 'OverconstrainedError') {
    return 'That microphone is not available. Pick another one.';
  }
  if (name === 'NotReadableError') {
    return 'The microphone is in use by another application.';
  }
  return 'Could not open the microphone.';
}

/**
 * Records a microphone and streams it to the DNA backend for transcription.
 *
 * This lives outside React on purpose. The transcription menu is unmounted and
 * remounted whenever the sidebar collapses or expands, and a recording has to
 * outlast that, so components subscribe to this object (see
 * `useInRoomTranscription`) instead of owning the audio graph themselves.
 */
export class InRoomRecorder {
  private state: InRoomState = IDLE;
  private listeners = new Set<() => void>();
  private levelListeners = new Set<(peak: number) => void>();

  private stream: MediaStream | null = null;
  private context: AudioContext | null = null;
  private socket: WebSocket | null = null;
  private lastAudibleAt = 0;
  private options: InRoomStartOptions | null = null;
  /** Names this recording to the backend, so a reconnect can carry it on. */
  private recordingId: string | null = null;
  /** True once the current socket has said `ready`. */
  private socketReady = false;
  /** Audio waiting to be sent, oldest first. */
  private queue: ArrayBuffer[] = [];
  private retryAttempt = 0;
  private retryTimer: ReturnType<typeof setTimeout> | null = null;
  private giveUpTimer: ReturnType<typeof setTimeout> | null = null;
  private heartbeat: ReturnType<typeof setInterval> | null = null;
  private lastHeardAt = 0;
  private pingSentAt = 0;
  /** Bumped on every start/stop so late callbacks from an old run are ignored. */
  private run = 0;

  getState = (): InRoomState => this.state;

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  /**
   * Peak level (0 to 1) of each 100 ms of audio. Separate from `subscribe` so
   * only the meter re-renders ten times a second.
   */
  subscribeLevel = (listener: (peak: number) => void): (() => void) => {
    this.levelListeners.add(listener);
    return () => this.levelListeners.delete(listener);
  };

  private setState(patch: Partial<InRoomState>): void {
    this.state = { ...this.state, ...patch };
    this.listeners.forEach((listener) => listener());
  }

  async start(options: InRoomStartOptions): Promise<void> {
    if (this.state.status !== 'idle') return;
    const run = ++this.run;
    const stale = () => run !== this.run;
    this.options = options;
    this.setState({
      ...IDLE,
      status: 'starting',
      sessionId: options.sessionId,
    });

    // Created before the first await so it counts as started by the click;
    // Safari leaves a context created later suspended.
    let context: AudioContext;
    try {
      context = new AudioContext();
    } catch {
      this.fail(run, 'This browser cannot record audio.');
      return;
    }
    this.context = context;

    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          ...(options.deviceId
            ? { deviceId: { exact: options.deviceId } }
            : {}),
          // The browser's call processing is tuned for one nearby voice and
          // smears a room; the transcriber does better with the raw signal.
          echoCancellation: false,
          noiseSuppression: false,
          autoGainControl: false,
        },
      });
    } catch (err) {
      this.fail(run, describeMicError(err));
      return;
    }
    if (stale()) {
      stream.getTracks().forEach((track) => track.stop());
      return;
    }
    this.stream = stream;
    // Fires when a USB recorder is unplugged mid-review.
    stream.getAudioTracks().forEach((track) => {
      track.addEventListener('ended', () =>
        this.fail(run, 'The microphone was disconnected.')
      );
    });

    try {
      await context.audioWorklet.addModule(WORKLET_URL);
      await context.resume();
    } catch {
      this.fail(run, 'This browser cannot record audio.');
      return;
    }
    if (stale()) return;

    const resampler = new PcmResampler(context.sampleRate, IN_ROOM_SAMPLE_RATE);
    const chunker = new PcmChunker();
    const source = context.createMediaStreamSource(stream);
    const capture = new AudioWorkletNode(context, 'dna-pcm-capture', {
      numberOfOutputs: 1,
      channelCountMode: 'max',
    });
    // Routed to the output through a zero gain: some browsers only run a
    // node that leads to the destination, and the room must not hear itself.
    const mute = context.createGain();
    mute.gain.value = 0;
    source.connect(capture).connect(mute).connect(context.destination);

    this.lastAudibleAt = Date.now();
    capture.port.onmessage = (event: MessageEvent<Float32Array>) => {
      if (stale()) return;
      for (const chunk of chunker.push(resampler.process(event.data))) {
        this.handleChunk(chunk);
      }
    };

    this.openSocket(run, options);
  }

  private handleChunk(chunk: Float32Array): void {
    const peak = peakLevel(chunk);
    this.levelListeners.forEach((listener) => listener(peak));

    const now = Date.now();
    if (peak >= SILENCE_PEAK) this.lastAudibleAt = now;
    if (this.state.status === 'recording') {
      const silent = now - this.lastAudibleAt >= SILENCE_WARNING_MS;
      if (silent !== this.state.silent) this.setState({ silent });
    }

    // Audio only flows once the backend says its transcriber is ready; until
    // then the meter runs so the user can check the microphone. From then on
    // every chunk is queued, so audio captured while the connection is down
    // is sent when it comes back.
    if (this.state.status === 'recording') {
      this.queue.push(chunk.buffer as ArrayBuffer);
      if (this.queue.length > MAX_QUEUED_CHUNKS) this.queue.shift();
      this.drain();
    }
  }

  /** Send queued audio, as much as the socket will take right now. */
  private drain(): void {
    const socket = this.socket;
    if (!this.socketReady || socket?.readyState !== WebSocket.OPEN) return;
    while (
      this.queue.length > 0 &&
      socket.bufferedAmount < MAX_BUFFERED_BYTES
    ) {
      socket.send(this.queue.shift()!);
    }
  }

  private openSocket(run: number, options: InRoomStartOptions): void {
    const stale = () => run !== this.run;
    let socket: WebSocket;
    try {
      socket = new WebSocket(
        inRoomAudioWsUrl(options.eventsWsUrl, options.sessionId, options.token)
      );
    } catch {
      this.fail(run, 'Could not connect to DNA.');
      return;
    }
    socket.binaryType = 'arraybuffer';
    this.socket = socket;

    socket.onopen = () => {
      if (stale()) return;
      socket.send(
        JSON.stringify({
          type: 'start',
          language: options.language,
          sample_rate: IN_ROOM_SAMPLE_RATE,
          ...(options.maxSpeakers ? { max_speakers: options.maxSpeakers } : {}),
          ...(this.recordingId ? { resume: this.recordingId } : {}),
        })
      );
    };

    socket.onmessage = (event) => {
      if (stale() || typeof event.data !== 'string') return;
      this.lastHeardAt = Date.now();
      let message: {
        type?: string;
        error?: string;
        status?: string;
        reason?: string;
        recording_id?: string;
      };
      try {
        message = JSON.parse(event.data);
      } catch {
        return;
      }
      switch (message.type) {
        case 'ready':
          this.socketReady = true;
          this.recordingId = message.recording_id ?? null;
          this.retryAttempt = 0;
          this.pingSentAt = 0;
          if (this.state.status === 'starting') {
            this.lastAudibleAt = Date.now();
            this.setState({ status: 'recording', startedAt: Date.now() });
            this.startHeartbeat(run);
          } else {
            this.clearGiveUp();
            this.setState({ connectionLost: false, reconnecting: false });
            this.drain();
          }
          break;
        case 'transcriber':
          this.setState({ reconnecting: message.status === 'reconnecting' });
          break;
        case 'stopped':
          this.fail(
            run,
            message.reason === 'superseded'
              ? 'Recording was taken over from another window.'
              : 'Recording was stopped.'
          );
          break;
        case 'error':
          this.fail(run, message.error || 'Transcription failed.');
          break;
      }
    };

    socket.onclose = (event) => {
      if (stale()) return;
      // 1008 is the backend refusing the connection outright (disabled,
      // signed out, unknown session); anything else is a dropped connection.
      if (event.code === 1008) {
        this.fail(
          run,
          `DNA refused the recording${event.reason ? `: ${event.reason}` : ''}.`
        );
      } else if (this.state.status === 'starting') {
        this.fail(run, 'Could not connect to DNA.');
      } else {
        this.connectionDropped(run);
      }
    };
  }

  /**
   * The connection to DNA went away mid-recording. Keep the microphone open,
   * hold the audio, and try to get back to the same recording.
   */
  private connectionDropped(run: number): void {
    if (run !== this.run || !this.options) return;
    const options = this.options;
    this.dropSocket();
    if (!this.state.connectionLost) {
      this.retryAttempt = 0;
      this.setState({ connectionLost: true, reconnecting: false });
      // On its own timer, so an attempt that hangs without failing cannot
      // keep the recording waiting past the limit.
      this.giveUpTimer = setTimeout(
        () =>
          this.fail(run, 'Lost the connection to DNA. Recording has stopped.'),
        RECONNECT_GIVE_UP_MS
      );
    }
    const delay =
      RECONNECT_DELAYS_MS[
        Math.min(this.retryAttempt, RECONNECT_DELAYS_MS.length - 1)
      ];
    this.retryAttempt++;
    this.retryTimer = setTimeout(() => {
      this.retryTimer = null;
      if (run === this.run) this.openSocket(run, options);
    }, delay);
  }

  private startHeartbeat(run: number): void {
    this.heartbeat = setInterval(() => {
      const socket = this.socket;
      if (
        run !== this.run ||
        !this.socketReady ||
        socket?.readyState !== WebSocket.OPEN
      ) {
        return;
      }
      const now = Date.now();
      // Judged against the ping, not the clock alone: a background tab's
      // timers can run a minute apart.
      if (this.pingSentAt && this.lastHeardAt < this.pingSentAt) {
        if (now - this.pingSentAt >= HEARTBEAT_TIMEOUT_MS) {
          this.connectionDropped(run);
        }
        return;
      }
      this.pingSentAt = now;
      socket.send(JSON.stringify({ type: 'ping', ts: now }));
    }, HEARTBEAT_MS);
  }

  private clearGiveUp(): void {
    if (this.giveUpTimer) clearTimeout(this.giveUpTimer);
    this.giveUpTimer = null;
  }

  private dropSocket(): void {
    const socket = this.socket;
    this.socket = null;
    this.socketReady = false;
    if (this.retryTimer) clearTimeout(this.retryTimer);
    this.retryTimer = null;
    if (socket) {
      socket.onopen = socket.onmessage = socket.onclose = null;
      if (socket.readyState <= WebSocket.OPEN) socket.close(1000);
    }
  }

  /** End the current run with an error, unless a newer run has replaced it. */
  private fail(run: number, error: string): void {
    if (run !== this.run) return;
    this.teardown();
    this.setState({ ...IDLE, error });
  }

  /** Stop recording. Safe to call in any state. */
  stop(): void {
    if (this.state.status === 'idle') {
      if (this.state.error) this.setState({ error: null });
      return;
    }
    const socket = this.socket;
    if (socket?.readyState === WebSocket.OPEN) {
      this.drain();
      // Lets the backend keep the sentence still in progress.
      socket.send(JSON.stringify({ type: 'stop' }));
    }
    this.teardown();
    this.setState(IDLE);
  }

  clearError(): void {
    if (this.state.error) this.setState({ error: null });
  }

  private teardown(): void {
    this.run++;
    const { stream, context } = this;
    this.dropSocket();
    this.clearGiveUp();
    if (this.heartbeat) clearInterval(this.heartbeat);
    this.heartbeat = null;
    this.stream = null;
    this.context = null;
    this.options = null;
    this.recordingId = null;
    this.queue = [];
    stream?.getTracks().forEach((track) => track.stop());
    void context?.close().catch(() => undefined);
    this.levelListeners.forEach((listener) => listener(0));
  }
}

/** The one recorder for this tab: a browser tab records one room at a time. */
export const inRoomRecorder = new InRoomRecorder();
