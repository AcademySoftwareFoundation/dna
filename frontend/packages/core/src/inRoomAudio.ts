/**
 * Audio helpers for in-room transcription. The backend's
 * `/ws/sessions/{id}/audio` endpoint takes 16 kHz mono float32 PCM in roughly
 * 100 ms frames; browsers capture at the hardware rate (44.1 or 48 kHz), so
 * the capture path resamples and re-chunks before sending.
 *
 * Everything here is plain arithmetic with no Web Audio dependency, so it can
 * be reused by any client and tested without a browser.
 */

export const IN_ROOM_SAMPLE_RATE = 16000;

/** Samples per frame sent to the backend: 100 ms at 16 kHz. */
export const IN_ROOM_CHUNK_SAMPLES = 1600;

/**
 * Streaming mono resampler. Feed it consecutive blocks; it carries the
 * fractional position between calls so block boundaries leave no seam.
 *
 * Downsampling averages every input sample that falls inside each output
 * sample's span (weighting the two it only partly covers), which doubles as
 * the low-pass filter that decimation needs. That is plenty for speech
 * recognition. Upsampling, which only happens with unusual hardware, uses
 * linear interpolation.
 */
export class PcmResampler {
  /** Input samples per output sample. */
  private readonly ratio: number;
  // Downsampling state: the sum collected for the output sample in progress
  // and how many input samples (fractional) it covers so far.
  private acc = 0;
  private filled = 0;
  // Upsampling state: the previous input sample and the read position
  // relative to it, in input samples.
  private prev: number | null = null;
  private phase = 0;

  constructor(inputRate: number, outputRate: number = IN_ROOM_SAMPLE_RATE) {
    if (!(inputRate > 0) || !(outputRate > 0)) {
      throw new Error('Sample rates must be positive');
    }
    this.ratio = inputRate / outputRate;
  }

  process(input: Float32Array): Float32Array {
    if (this.ratio === 1) return input;
    return this.ratio > 1 ? this.downsample(input) : this.upsample(input);
  }

  private downsample(input: Float32Array): Float32Array {
    const ratio = this.ratio;
    const out = new Float32Array(
      Math.ceil((this.filled + input.length) / ratio)
    );
    let n = 0;
    let acc = this.acc;
    let filled = this.filled;
    for (let i = 0; i < input.length; i++) {
      const x = input[i];
      const room = ratio - filled;
      if (room > 1 + 1e-9) {
        acc += x;
        filled += 1;
      } else {
        // This sample straddles the boundary (or lands exactly on it): the
        // part inside finishes the output sample, the rest starts the next.
        const inside = Math.min(1, Math.max(0, room));
        out[n++] = (acc + x * inside) / ratio;
        acc = x * (1 - inside);
        filled = 1 - inside;
      }
    }
    this.acc = acc;
    this.filled = filled;
    return n === out.length ? out : out.subarray(0, n);
  }

  private upsample(input: Float32Array): Float32Array {
    const out: number[] = [];
    let prev = this.prev;
    let phase = this.phase;
    for (let i = 0; i < input.length; i++) {
      const x = input[i];
      if (prev === null) {
        prev = x;
        continue;
      }
      while (phase < 1) {
        out.push(prev + (x - prev) * phase);
        phase += this.ratio;
      }
      phase -= 1;
      prev = x;
    }
    this.prev = prev;
    this.phase = phase;
    return Float32Array.from(out);
  }
}

/**
 * Regroups a stream of arbitrarily sized blocks into fixed-size frames. Each
 * emitted frame is a fresh buffer, safe to hand to `WebSocket.send`.
 */
export class PcmChunker {
  private buffer: Float32Array;
  private length = 0;

  constructor(private readonly chunkSamples: number = IN_ROOM_CHUNK_SAMPLES) {
    this.buffer = new Float32Array(chunkSamples);
  }

  push(samples: Float32Array): Float32Array[] {
    const chunks: Float32Array[] = [];
    let offset = 0;
    while (offset < samples.length) {
      const take = Math.min(
        this.chunkSamples - this.length,
        samples.length - offset
      );
      this.buffer.set(samples.subarray(offset, offset + take), this.length);
      this.length += take;
      offset += take;
      if (this.length === this.chunkSamples) {
        chunks.push(this.buffer);
        this.buffer = new Float32Array(this.chunkSamples);
        this.length = 0;
      }
    }
    return chunks;
  }
}

/** Loudest absolute sample in a block, 0 to 1. */
export function peakLevel(samples: Float32Array): number {
  let peak = 0;
  for (let i = 0; i < samples.length; i++) {
    const v = Math.abs(samples[i]);
    if (v > peak) peak = v;
  }
  return Math.min(1, peak);
}

/**
 * Map a linear peak (0 to 1) onto a 0 to 1 meter position on a decibel scale,
 * so quiet speech still moves the meter. `floorDb` is the bottom of the meter.
 */
export function levelToMeter(peak: number, floorDb = -60): number {
  if (!(peak > 0)) return 0;
  const db = 20 * Math.log10(peak);
  return Math.min(1, Math.max(0, 1 - db / floorDb));
}

/**
 * URL of the in-room audio socket, derived from the events socket URL
 * (`VITE_WS_URL`, e.g. `ws://localhost:8000/ws`) since both live under `/ws`.
 */
export function inRoomAudioWsUrl(
  eventsWsUrl: string,
  sessionId: string,
  token: string | null
): string {
  const base = eventsWsUrl.trim().replace(/\/+$/, '');
  const url = `${base}/sessions/${encodeURIComponent(sessionId)}/audio`;
  return token ? `${url}?token=${encodeURIComponent(token)}` : url;
}
