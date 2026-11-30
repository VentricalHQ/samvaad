// Pure PCM helpers for the browser audio path. The capture worklet only forwards raw Float32
// blocks; resampling and chunking live here so they can be unit-tested.

export const TARGET_RATE = 16000;
export const CHUNK_SAMPLES = 1600; // 100 ms at 16 kHz = 3,200 bytes of int16

function toInt16(x: number): number {
  const c = Math.max(-1, Math.min(1, x));
  return Math.round(c < 0 ? c * 32768 : c * 32767);
}

// Streaming downsampler: each output sample is the weighted average of the input samples it
// covers (a box filter, enough to avoid aliasing for speech). Output does not depend on how
// the input is split into blocks.
export class Downsampler {
  private buf = new Float32Array(0);
  private pos = 0; // fractional read position into buf
  private readonly ratio: number;

  constructor(srcRate: number, dstRate = TARGET_RATE) {
    this.ratio = srcRate / dstRate;
  }

  push(input: Float32Array): Int16Array {
    const merged = new Float32Array(this.buf.length + input.length);
    merged.set(this.buf);
    merged.set(input, this.buf.length);
    this.buf = merged;

    const out: number[] = [];
    while (this.pos + this.ratio <= this.buf.length + 1e-9) {
      const start = this.pos;
      const end = start + this.ratio;
      let sum = 0;
      for (let i = Math.floor(start); i < Math.ceil(end - 1e-9) && i < this.buf.length; i++) {
        sum += this.buf[i] * (Math.min(i + 1, end) - Math.max(i, start));
      }
      out.push(toInt16(sum / this.ratio));
      this.pos = end;
    }
    const drop = Math.min(Math.floor(this.pos), this.buf.length);
    this.buf = this.buf.slice(drop);
    this.pos -= drop;
    return Int16Array.from(out);
  }
}

// Collects int16 samples and emits exactly-sized 100 ms chunks (3,200 bytes).
export class Pcm16Chunker {
  private pending = new Int16Array(0);

  push(samples: Int16Array): ArrayBuffer[] {
    const merged = new Int16Array(this.pending.length + samples.length);
    merged.set(this.pending);
    merged.set(samples, this.pending.length);
    const chunks: ArrayBuffer[] = [];
    let i = 0;
    for (; i + CHUNK_SAMPLES <= merged.length; i += CHUNK_SAMPLES) {
      chunks.push(merged.slice(i, i + CHUNK_SAMPLES).buffer);
    }
    this.pending = merged.slice(i);
    return chunks;
  }
}

export function int16ToFloat32(pcm: Int16Array): Float32Array<ArrayBuffer> {
  return Float32Array.from(pcm, (v) => (v < 0 ? v / 32768 : v / 32767));
}

export function rms(block: Float32Array): number {
  if (block.length === 0) return 0;
  let s = 0;
  for (const v of block) s += v * v;
  return Math.sqrt(s / block.length);
}
