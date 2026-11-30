import { audioConstraintsFor, type InputMode } from "./inputMode";
import { callStart } from "@/lib/callStart";
import { Downsampler, Pcm16Chunker, int16ToFloat32, rms } from "./pcm";

// Browser side of the call audio: mic -> /api/audio (16 kHz int16, 100 ms chunks) and
// /api/audio -> speakers. The server paces the downlink in real time, so playback just
// schedules each chunk back to back; a {"type":"stop"} message drops everything queued.

export type EngineOptions = {
  inputId: string; // "" = browser default
  outputId: string; // "" = browser default
  mode: InputMode;
  onLevel: (rms: number) => void;
  onClose: (reason: string) => void;
};

const PLAY_LEAD_S = 0.05; // small cushion when playback starts or has underrun

export class AudioEngine {
  private closed = false;
  private rate = 24000;
  private nextTime = 0;
  private sources = new Set<AudioBufferSourceNode>();

  private constructor(
    private ws: WebSocket,
    private stream: MediaStream,
    private capCtx: AudioContext,
    private playCtx: AudioContext,
    private opts: EngineOptions,
  ) {}

  static async start(opts: EngineOptions): Promise<AudioEngine> {
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        deviceId: opts.inputId ? { exact: opts.inputId } : undefined,
        channelCount: 1,
        // Phone line (BlackHole): raw audio, browser DSP would mangle it. Laptop mic: cleanup on.
        ...audioConstraintsFor(opts.mode),
      },
    });
    const capCtx = new AudioContext();
    const playCtx = new AudioContext();
    try {
      if (opts.outputId && "setSinkId" in playCtx) {
        await (playCtx as AudioContext & { setSinkId(id: string): Promise<void> }).setSinkId(opts.outputId);
      }
      await capCtx.audioWorklet.addModule("/capture-worklet.js");
      await Promise.all([capCtx.resume(), playCtx.resume()]);
      const ws = await AudioEngine.openSocket();
      const engine = new AudioEngine(ws, stream, capCtx, playCtx, opts);
      engine.wire();
      return engine;
    } catch (e) {
      stream.getTracks().forEach((t) => t.stop());
      void capCtx.close();
      void playCtx.close();
      throw e;
    }
  }

  private static openSocket(): Promise<WebSocket> {
    return new Promise((resolve, reject) => {
      const proto = location.protocol === "https:" ? "wss" : "ws";
      const ws = new WebSocket(`${proto}://${location.host}/api/audio`);
      ws.binaryType = "arraybuffer";
      ws.onopen = () => resolve(ws);
      ws.onerror = () => reject(new Error("Could not open the audio connection to the server"));
      ws.onclose = (ev) =>
        reject(new Error(ev.code === 4409 ? "Audio is already connected in another tab" : "Audio connection refused"));
    });
  }

  private wire() {
    const down = new Downsampler(this.capCtx.sampleRate);
    const chunker = new Pcm16Chunker();
    const node = new AudioWorkletNode(this.capCtx, "capture");
    node.port.onmessage = (e: MessageEvent<Float32Array>) => {
      if (this.closed) return;
      this.opts.onLevel(rms(e.data));
      for (const chunk of chunker.push(down.push(e.data))) {
        if (this.ws.readyState === WebSocket.OPEN) this.ws.send(chunk);
      }
    };
    // The worklet is only pulled by the graph if it reaches the destination; mute it.
    const mute = this.capCtx.createGain();
    mute.gain.value = 0;
    this.capCtx.createMediaStreamSource(this.stream).connect(node);
    node.connect(mute).connect(this.capCtx.destination);

    this.stream.getAudioTracks()[0]?.addEventListener("ended", () => this.close("Microphone was disconnected"));
    this.ws.onmessage = (e) => this.onMessage(e.data);
    this.ws.onclose = () => this.close("Connection to the server closed");
    this.ws.onerror = () => this.close("Audio connection error");
  }

  private onMessage(data: unknown) {
    if (typeof data === "string") {
      const msg = JSON.parse(data) as { type: string; rate?: number };
      if (msg.type === "format" && msg.rate) this.rate = msg.rate;
      else if (msg.type === "stop") this.flush();
    } else if (data instanceof ArrayBuffer && data.byteLength >= 2) {
      this.play(new Int16Array(data, 0, Math.floor(data.byteLength / 2)));
    }
  }

  private play(pcm: Int16Array) {
    callStart.mark("firstAudio"); // the first words reached the browser (timed while a call is starting)
    const samples = int16ToFloat32(pcm);
    const buf = this.playCtx.createBuffer(1, samples.length, this.rate);
    buf.copyToChannel(samples, 0);
    const src = this.playCtx.createBufferSource();
    src.buffer = buf;
    src.connect(this.playCtx.destination);
    const now = this.playCtx.currentTime;
    const at = Math.max(this.nextTime, now + PLAY_LEAD_S);
    src.start(at);
    this.nextTime = at + buf.duration;
    this.sources.add(src);
    src.onended = () => this.sources.delete(src);
  }

  // Barge-in: stop everything queued or playing, immediately.
  private flush() {
    for (const s of this.sources) {
      s.onended = null;
      try { s.stop(); } catch { /* already finished */ }
    }
    this.sources.clear();
    this.nextTime = 0;
  }

  private close(reason: string) {
    if (this.closed) return;
    this.closed = true;
    this.flush();
    this.stream.getTracks().forEach((t) => t.stop());
    void this.capCtx.close();
    void this.playCtx.close();
    if (this.ws.readyState <= WebSocket.OPEN) this.ws.close();
    this.opts.onClose(reason);
  }

  stop() {
    this.close("Disconnected");
  }
}
