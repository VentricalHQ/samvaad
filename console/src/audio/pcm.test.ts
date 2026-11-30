import { describe, expect, it } from "vitest";
import { Downsampler, Pcm16Chunker, int16ToFloat32, rms } from "./pcm";

const sine = (n: number, rate: number, hz = 440, amp = 0.5) =>
  Float32Array.from({ length: n }, (_, i) => amp * Math.sin((2 * Math.PI * hz * i) / rate));

describe("Downsampler", () => {
  it("48 kHz -> 16 kHz keeps the duration (1 s in, 16000 samples out)", () => {
    const out = new Downsampler(48000).push(sine(48000, 48000));
    expect(Math.abs(out.length - 16000)).toBeLessThanOrEqual(1);
  });

  it("44.1 kHz -> 16 kHz keeps the duration", () => {
    const out = new Downsampler(44100).push(sine(44100, 44100));
    expect(Math.abs(out.length - 16000)).toBeLessThanOrEqual(1);
  });

  it("16 kHz passes through unchanged", () => {
    const x = sine(1600, 16000);
    const out = new Downsampler(16000).push(x);
    expect(out.length).toBe(1600);
    expect(out[10]).toBe(Math.round(x[10] * 32767));
  });

  it("is independent of how the input is split into blocks", () => {
    const x = sine(9600, 48000);
    const whole = new Downsampler(48000).push(x);
    const d = new Downsampler(48000);
    const parts: number[] = [];
    for (let i = 0; i < x.length; i += 128) parts.push(...d.push(x.subarray(i, i + 128)));
    expect(parts).toEqual(Array.from(whole));
  });

  it("preserves a 440 Hz tone's level (box filter, no big loss)", () => {
    const out = new Downsampler(48000).push(sine(48000, 48000, 440, 0.5));
    const level = rms(Float32Array.from(out, (v) => v / 32768));
    expect(level).toBeGreaterThan(0.33); // 0.5/sqrt2 = 0.354
    expect(level).toBeLessThan(0.37);
  });

  it("clips out-of-range samples to int16", () => {
    const out = new Downsampler(16000).push(Float32Array.from([2, -2, 0]));
    expect(Array.from(out)).toEqual([32767, -32768, 0]);
  });
});

describe("Pcm16Chunker", () => {
  it("emits exactly 3200-byte chunks and keeps the remainder", () => {
    const c = new Pcm16Chunker();
    expect(c.push(new Int16Array(1000))).toHaveLength(0);
    const chunks = c.push(new Int16Array(2300)); // 3300 total = 2 chunks + 100 left
    expect(chunks).toHaveLength(2);
    expect(chunks.every((b) => b.byteLength === 3200)).toBe(true);
    expect(c.push(new Int16Array(1500))).toHaveLength(1); // 100 + 1500 = 1600
  });
});

describe("helpers", () => {
  it("int16ToFloat32 maps full scale to about +-1", () => {
    const f = int16ToFloat32(Int16Array.from([32767, -32768, 0]));
    expect(f[0]).toBeCloseTo(1, 4);
    expect(f[1]).toBe(-1);
    expect(f[2]).toBe(0);
  });
  it("rms of silence is 0", () => expect(rms(new Float32Array(128))).toBe(0));
});
