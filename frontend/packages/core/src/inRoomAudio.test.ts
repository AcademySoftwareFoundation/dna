import { describe, it, expect } from 'vitest';
import {
  PcmChunker,
  PcmResampler,
  inRoomAudioWsUrl,
  levelToMeter,
  peakLevel,
} from './inRoomAudio';

function sine(freq: number, rate: number, seconds: number): Float32Array {
  const out = new Float32Array(Math.round(rate * seconds));
  for (let i = 0; i < out.length; i++) {
    out[i] = Math.sin((2 * Math.PI * freq * i) / rate);
  }
  return out;
}

function concat(parts: Float32Array[]): Float32Array {
  const out = new Float32Array(parts.reduce((n, p) => n + p.length, 0));
  let offset = 0;
  for (const p of parts) {
    out.set(p, offset);
    offset += p.length;
  }
  return out;
}

function rms(samples: Float32Array): number {
  let sum = 0;
  for (const v of samples) sum += v * v;
  return Math.sqrt(sum / samples.length);
}

describe('PcmResampler', () => {
  it('passes 16 kHz input straight through', () => {
    const input = new Float32Array([0.1, -0.2, 0.3]);
    expect(new PcmResampler(16000).process(input)).toBe(input);
  });

  it('averages groups of three for 48 kHz input', () => {
    const out = new PcmResampler(48000).process(
      new Float32Array([0.3, 0.6, 0.9, -0.3, -0.3, -0.3])
    );
    expect(Array.from(out)).toHaveLength(2);
    expect(out[0]).toBeCloseTo(0.6);
    expect(out[1]).toBeCloseTo(-0.3);
  });

  it.each([44100, 48000, 96000])(
    'produces one second of 16 kHz audio from one second at %i Hz',
    (rate) => {
      const out = new PcmResampler(rate).process(sine(440, rate, 1));
      expect(Math.abs(out.length - 16000)).toBeLessThanOrEqual(1);
    }
  );

  it('keeps a speech-band tone at close to full strength', () => {
    const out = new PcmResampler(44100).process(sine(440, 44100, 1));
    // A full-scale sine has an RMS of 0.707.
    expect(rms(out)).toBeGreaterThan(0.69);
    expect(rms(out)).toBeLessThan(0.72);
  });

  it('gives the same result however the input is split into blocks', () => {
    const input = sine(300, 44100, 0.5);
    const whole = new PcmResampler(44100).process(input);

    const streaming = new PcmResampler(44100);
    const parts: Float32Array[] = [];
    for (let i = 0; i < input.length; i += 128) {
      parts.push(streaming.process(input.subarray(i, i + 128)).slice());
    }
    const joined = concat(parts);

    expect(joined.length).toBe(whole.length);
    for (let i = 0; i < whole.length; i++) {
      expect(joined[i]).toBeCloseTo(whole[i], 5);
    }
  });

  it('upsamples lower-rate input by interpolation', () => {
    const out = new PcmResampler(8000).process(sine(200, 8000, 1));
    expect(Math.abs(out.length - 16000)).toBeLessThanOrEqual(2);
    expect(rms(out)).toBeGreaterThan(0.68);
  });

  it('rejects nonsense rates', () => {
    expect(() => new PcmResampler(0)).toThrow();
  });
});

describe('PcmChunker', () => {
  it('emits fixed-size frames and carries the remainder', () => {
    const chunker = new PcmChunker(4);
    expect(chunker.push(new Float32Array([1, 2, 3]))).toEqual([]);

    const chunks = chunker.push(new Float32Array([4, 5, 6, 7, 8, 9]));

    expect(chunks.map((c) => Array.from(c))).toEqual([
      [1, 2, 3, 4],
      [5, 6, 7, 8],
    ]);
    expect(chunker.push(new Float32Array([10, 11, 12])).map((c) => Array.from(c))).toEqual([
      [9, 10, 11, 12],
    ]);
  });

  it('hands out a new buffer for every frame', () => {
    const chunker = new PcmChunker(2);
    const [a, b] = chunker.push(new Float32Array([1, 2, 3, 4]));
    expect(a.buffer).not.toBe(b.buffer);
    expect(a.byteLength).toBe(8);
  });

  it('defaults to 100 ms frames', () => {
    const chunks = new PcmChunker().push(new Float32Array(3200));
    expect(chunks.map((c) => c.length)).toEqual([1600, 1600]);
  });
});

describe('levels', () => {
  it('finds the loudest sample', () => {
    expect(peakLevel(new Float32Array([0.1, -0.5, 0.2]))).toBeCloseTo(0.5);
    expect(peakLevel(new Float32Array([0, 0]))).toBe(0);
    expect(peakLevel(new Float32Array([1.7]))).toBe(1);
  });

  it('maps peaks onto a decibel meter', () => {
    expect(levelToMeter(0)).toBe(0);
    expect(levelToMeter(1)).toBe(1);
    expect(levelToMeter(0.001)).toBeCloseTo(0); // -60 dB
    expect(levelToMeter(0.0316)).toBeCloseTo(0.5, 1); // -30 dB
  });
});

describe('inRoomAudioWsUrl', () => {
  it('builds the audio socket URL beside the events socket', () => {
    expect(inRoomAudioWsUrl('ws://localhost:8000/ws', 'abc', 'me@example.com')).toBe(
      'ws://localhost:8000/ws/sessions/abc/audio?token=me%40example.com'
    );
  });

  it('tolerates a trailing slash and a missing token', () => {
    expect(inRoomAudioWsUrl('wss://dna.studio/ws/', 'a b', null)).toBe(
      'wss://dna.studio/ws/sessions/a%20b/audio'
    );
  });
});
