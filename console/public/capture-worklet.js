// Forwards each 128-frame mic block to the main thread, where it is resampled to 16 kHz int16
// and chunked (src/audio/pcm.ts). Kept trivial so the resampling math can be unit-tested.
class Capture extends AudioWorkletProcessor {
  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (ch) {
      const copy = ch.slice();
      this.port.postMessage(copy, [copy.buffer]);
    }
    return true;
  }
}
registerProcessor("capture", Capture);
