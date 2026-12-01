import { Downsampler, Pcm16Chunker } from "@/audio/pcm";
import { encodeWav } from "./wav";

export const MAX_RECORD_MS = 60_000; // the backend takes at most 60 s of audio per run
const RATE = 16000;

export type MicRecording = { stop: () => Promise<File>; cancel: () => void };

// Why the microphone could not start, in words for the page.
export function micProblem(err: unknown): string {
  const name = err instanceof DOMException ? err.name : "";
  if (name === "NotAllowedError" || name === "SecurityError") return "The browser blocked the microphone. Allow it from the address bar and try again.";
  if (name === "NotFoundError" || name === "OverconstrainedError") return "No microphone was found.";
  if (name === "NotReadableError") return "Another app is using the microphone.";
  return err instanceof Error && err.message ? err.message : "The microphone could not start.";
}

export const micAvailable = () => typeof navigator !== "undefined" && !!navigator.mediaDevices?.getUserMedia && typeof MediaRecorder !== "undefined";

// Records the microphone until `stop()` (or `maxMs`), then returns it as a 16 kHz mono WAV, the way a phone line sounds to the listeners.
// Browser noise suppression and echo cancellation are off, so a lab tests the model and not the browser's filter.
// `onPcm` (optional) also gets the microphone as 100 ms chunks of 16 kHz PCM16, for live listening.
export async function startRecording(onTick: (ms: number) => void, onLimit: () => void, maxMs = MAX_RECORD_MS, onPcm?: (pcm: ArrayBuffer) => void): Promise<MicRecording> {
  if (!micAvailable()) throw new Error("The microphone needs a secure page: open the console on localhost or over https.");
  const stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: false, noiseSuppression: false, autoGainControl: false } });
  const rec = new MediaRecorder(stream);
  const chunks: Blob[] = [];
  rec.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
  const t0 = performance.now();
  let limited = false;
  const timer = setInterval(() => {
    const ms = performance.now() - t0;
    onTick(ms);
    if (ms >= maxMs && !limited) { limited = true; onLimit(); }
  }, 200);
  let tap: AudioContext | null = null;
  if (onPcm) {
    tap = new AudioContext();
    await tap.resume(); // a context made outside a click starts suspended, and a suspended one hears nothing
    await tap.audioWorklet.addModule("/capture-worklet.js");
    const down = new Downsampler(tap.sampleRate), chunker = new Pcm16Chunker();
    const node = new AudioWorkletNode(tap, "capture");
    node.port.onmessage = (e: MessageEvent<Float32Array>) => { for (const c of chunker.push(down.push(e.data))) onPcm(c); };
    const mute = tap.createGain();
    mute.gain.value = 0;
    tap.createMediaStreamSource(stream).connect(node);
    node.connect(mute).connect(tap.destination);
  }
  const release = () => { clearInterval(timer); stream.getTracks().forEach((t) => t.stop()); void tap?.close(); };
  rec.start(250);

  return {
    cancel: () => { release(); if (rec.state !== "inactive") rec.stop(); },
    stop: () => new Promise<File>((resolve, reject) => {
      rec.onstop = async () => {
        release();
        try {
          const ctx = new AudioContext();
          const decoded = await ctx.decodeAudioData(await new Blob(chunks).arrayBuffer());
          void ctx.close();
          const off = new OfflineAudioContext(1, Math.max(1, Math.ceil(decoded.duration * RATE)), RATE);
          const src = off.createBufferSource();
          src.buffer = decoded; src.connect(off.destination); src.start();
          const mono = (await off.startRendering()).getChannelData(0);
          resolve(new File([encodeWav(mono, RATE)], `recording-${Date.now()}.wav`, { type: "audio/wav" }));
        } catch (e) { reject(e); }
      };
      if (rec.state === "inactive") rec.onstop(new Event("stop")); else rec.stop();
    }),
  };
}
