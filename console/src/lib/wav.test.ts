import { describe, expect, it } from "vitest";
import { encodeWav, fmtElapsed } from "./wav";

const ascii = (v: DataView, at: number, n: number) => String.fromCharCode(...Array.from({ length: n }, (_, i) => v.getUint8(at + i)));

describe("encodeWav", () => {
  it("writes a mono 16-bit PCM header at the given rate", () => {
    const v = new DataView(encodeWav(new Float32Array(160), 16000));
    expect(ascii(v, 0, 4)).toBe("RIFF");
    expect(ascii(v, 8, 4)).toBe("WAVE");
    expect(ascii(v, 12, 4)).toBe("fmt ");
    expect(v.getUint16(20, true)).toBe(1);       // PCM
    expect(v.getUint16(22, true)).toBe(1);       // mono
    expect(v.getUint32(24, true)).toBe(16000);   // sample rate
    expect(v.getUint32(28, true)).toBe(32000);   // bytes per second
    expect(v.getUint16(34, true)).toBe(16);      // bits
    expect(ascii(v, 36, 4)).toBe("data");
    expect(v.getUint32(40, true)).toBe(320);     // 160 samples x 2 bytes
    expect(v.getUint32(4, true)).toBe(36 + 320);
    expect(v.byteLength).toBe(44 + 320);
  });
  it("converts floats to 16-bit and clips what is out of range", () => {
    const v = new DataView(encodeWav(new Float32Array([0, 0.5, -0.5, 1, -1, 2, -3]), 8000));
    const s = (i: number) => v.getInt16(44 + i * 2, true);
    expect([s(0), s(1), s(2), s(3), s(4), s(5), s(6)]).toEqual([0, 16384, -16384, 32767, -32768, 32767, -32768]);
  });
  it("handles an empty recording", () => {
    expect(encodeWav(new Float32Array(0), 16000).byteLength).toBe(44);
  });
});

describe("fmtElapsed", () => {
  it("shows minutes and seconds", () => {
    expect(fmtElapsed(0)).toBe("0:00");
    expect(fmtElapsed(7400)).toBe("0:07");
    expect(fmtElapsed(65_000)).toBe("1:05");
    expect(fmtElapsed(-5)).toBe("0:00");
  });
});
