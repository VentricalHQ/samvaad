import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { useCall } from "@/features/call/CallProvider";
import { backoffMs, DENIED_HELP, DEVICE_MISSING_NOTICE, planAutoConnect, shouldAutoReconnect, type PermState } from "./autoConnect";
import { AudioEngine } from "./engine";
import { defaultInputMode, type InputMode } from "./inputMode";

export type AudioState = "idle" | "connecting" | "connected" | "error";
export type Device = { id: string; label: string };

const IN_KEY = "voice.ui.audio.input";
const OUT_KEY = "voice.ui.audio.output";
const MODE_KEY = "voice.ui.audio.mode";
// null = never saved (distinct from "" = the browser default).
const readRaw = (k: string): string | null => { try { return localStorage.getItem(k); } catch { return null; } };
const read = (k: string) => readRaw(k) ?? "";
const write = (k: string, v: string) => { try { localStorage.setItem(k, v); } catch { /* storage unavailable */ } };

type Ctx = {
  state: AudioState;
  error: string | null;
  secure: boolean;
  level: number;
  inputs: Device[];
  outputs: Device[];
  inputId: string;
  outputId: string;
  canPickOutput: boolean;
  inputMode: InputMode;
  perm: PermState; // the browser's microphone permission
  notice: string | null; // e.g. a saved device that is gone
  autoPending: boolean; // still deciding whether to connect on its own (do not pop the setup drawer yet)
  retrying: boolean; // waiting to reconnect after a drop
  setInputMode: (m: InputMode) => void;
  setInputId: (id: string) => void;
  setOutputId: (id: string) => void;
  connect: () => Promise<void>;
  disconnect: () => void;
};
const AudioContextValue = createContext<Ctx | null>(null);

// Page must be localhost or https for getUserMedia / setSinkId.
const isSecure = () => window.isSecureContext && !!navigator.mediaDevices?.getUserMedia;

async function queryMic(): Promise<{ state: PermState; status: PermissionStatus | null }> {
  try {
    const status = await navigator.permissions.query({ name: "microphone" as PermissionName });
    return { state: status.state as PermState, status };
  } catch {
    return { state: "unsupported", status: null }; // not every browser supports this query
  }
}

// Owns the browser audio connection for the whole app, so it survives page navigation.
// It lives inside CallProvider because it must not reconnect while a call is running.
export function AudioProvider({ children }: { children: ReactNode }) {
  const { status: callStatus } = useCall();
  const callLive = callStatus === "on_call" || callStatus === "handover";
  const secure = isSecure();

  const [state, setState] = useState<AudioState>("idle");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [level, setLevel] = useState(0);
  const [inputs, setInputs] = useState<Device[]>([]);
  const [outputs, setOutputs] = useState<Device[]>([]);
  const [inputId, setInput] = useState(() => read(IN_KEY));
  const [outputId, setOutput] = useState(() => read(OUT_KEY));
  // An explicit choice sticks; until then the mode follows the selected input device's name.
  const [modeChoice, setModeChoice] = useState<InputMode | null>(() => {
    const v = read(MODE_KEY);
    return v === "phone" || v === "laptop" ? v : null;
  });
  const [perm, setPerm] = useState<PermState>("prompt");
  const [autoPending, setAutoPending] = useState(secure); // true until the first plan is decided
  const [retrying, setRetrying] = useState(false);

  const engine = useRef<AudioEngine | null>(null);
  const levelRef = useRef(0);
  const wantConnected = useRef(false); // connected on purpose: only then do we reconnect on our own
  const attempt = useRef(0);
  const permRef = useRef<PermState>("prompt");
  const modeChoiceRef = useRef(modeChoice);
  modeChoiceRef.current = modeChoice;
  const sel = useRef({ inputId, outputId });
  sel.current = { inputId, outputId };

  const selected = inputs.find((d) => d.id === (inputId || "default"));
  const inputMode: InputMode = modeChoice ?? defaultInputMode(selected?.label);

  const refreshDevices = useCallback(async (): Promise<{ inputs: Device[]; outputs: Device[] }> => {
    if (!secure) return { inputs: [], outputs: [] };
    const all = await navigator.mediaDevices.enumerateDevices();
    const pick = (kind: MediaDeviceKind, fallback: string): Device[] =>
      all.filter((d) => d.kind === kind && d.deviceId).map((d, i) => ({ id: d.deviceId, label: d.label || `${fallback} ${i + 1}` }));
    const found = { inputs: pick("audioinput", "Microphone"), outputs: pick("audiooutput", "Speaker") };
    setInputs(found.inputs);
    setOutputs(found.outputs);
    return found;
  }, [secure]);

  useEffect(() => {
    void refreshDevices();
    if (!secure) return;
    const again = () => void refreshDevices();
    navigator.mediaDevices.addEventListener("devicechange", again);
    return () => navigator.mediaDevices.removeEventListener("devicechange", again);
  }, [refreshDevices, secure]);

  // Level arrives ~375x/s from the worklet; render it at 10 Hz.
  useEffect(() => {
    if (state !== "connected") { setLevel(0); return; }
    const t = setInterval(() => setLevel(levelRef.current), 100);
    return () => clearInterval(t);
  }, [state]);

  useEffect(() => () => { wantConnected.current = false; engine.current?.stop(); }, []);

  // `auto` = no user gesture behind this call. It may only run when the browser has already granted
  // the microphone: anything else would pop a permission prompt out of nowhere.
  const connectWith = useCallback(async (o: { inputId: string; outputId: string; mode: InputMode; auto: boolean }) => {
    if (!secure) {
      setState("error");
      setError("Browser audio needs a secure page: open the console at http://localhost or over https.");
      return;
    }
    if (o.auto && permRef.current !== "granted") return;
    setState("connecting");
    setError(null);
    try {
      engine.current = await AudioEngine.start({
        inputId: o.inputId,
        outputId: o.outputId,
        mode: o.mode,
        onLevel: (v) => { levelRef.current = v; },
        onClose: (reason) => {
          engine.current = null;
          setState(reason === "Disconnected" ? "idle" : "error");
          setError(reason === "Disconnected" ? null : reason);
        },
      });
      wantConnected.current = true;
      attempt.current = 0;
      setRetrying(false);
      setNotice(null);
      write(IN_KEY, o.inputId); // remember what worked, so a refresh can reconnect silently
      write(OUT_KEY, o.outputId);
      setInput(o.inputId);
      setOutput(o.outputId);
      setState("connected");
      void refreshDevices(); // labels become available once mic permission is granted
    } catch (e) {
      const denied = e instanceof DOMException && (e.name === "NotAllowedError" || e.name === "SecurityError");
      if (denied) { permRef.current = "denied"; setPerm("denied"); }
      setState("error");
      setError(denied ? DENIED_HELP : e instanceof Error ? e.message : String(e));
    }
  }, [secure, refreshDevices]);

  const modeFor = useCallback((id: string, list: Device[]): InputMode =>
    modeChoiceRef.current ?? defaultInputMode(list.find((d) => d.id === (id || "default"))?.label), []);

  // On load, and whenever the browser's permission changes: connect by ourselves if (and only if) the
  // microphone is already granted and the saved devices still exist.
  const runPlan = useCallback(async (p: PermState) => {
    const found = await refreshDevices();
    const plan = planAutoConnect(
      p,
      { inputId: readRaw(IN_KEY), outputId: readRaw(OUT_KEY) },
      { inputs: found.inputs.map((d) => d.id), outputs: found.outputs.map((d) => d.id) },
    );
    if (plan.action === "connect") {
      await connectWith({ inputId: plan.inputId, outputId: plan.outputId, mode: modeFor(plan.inputId, found.inputs), auto: true });
    } else if (plan.action === "device-missing") {
      setInput(""); setOutput(""); // fall back to the defaults, but let the operator confirm
      setNotice(DEVICE_MISSING_NOTICE);
    } else if (plan.action === "denied") {
      setError(DENIED_HELP);
    }
    setAutoPending(false);
  }, [refreshDevices, connectWith, modeFor]);

  useEffect(() => {
    if (!secure) return;
    let status: PermissionStatus | null = null;
    let cancelled = false;
    void (async () => {
      const q = await queryMic();
      if (cancelled) return;
      status = q.status;
      permRef.current = q.state;
      setPerm(q.state);
      await runPlan(q.state);
      if (status) {
        status.onchange = () => {
          const next = status!.state as PermState;
          permRef.current = next;
          setPerm(next);
          if (next === "granted") { setError(null); if (!engine.current) void runPlan(next); }
          else if (next === "denied") setError(DENIED_HELP);
        };
      }
    })();
    return () => { cancelled = true; if (status) status.onchange = null; };
    // runs once: runPlan/refreshDevices are stable for a given `secure`
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [secure]);

  // After a drop (page refresh handled above; this covers a server or pod restart) retry with
  // exponential backoff, only while idle and only when no prompt can appear.
  useEffect(() => {
    if (!shouldAutoReconnect({ wantConnected: wantConnected.current, perm, callLive, state })) { setRetrying(false); return; }
    setRetrying(true);
    const timer = setTimeout(() => {
      attempt.current += 1;
      const { inputId: i, outputId: o } = sel.current;
      void connectWith({ inputId: i, outputId: o, mode: modeFor(i, inputs), auto: true });
    }, backoffMs(attempt.current));
    return () => clearTimeout(timer);
  }, [state, perm, callLive, connectWith, modeFor, inputs]);

  const connect = useCallback(async () => {
    setNotice(null);
    await connectWith({ inputId, outputId, mode: inputMode, auto: false }); // a click: a prompt is fine
  }, [connectWith, inputId, outputId, inputMode]);

  const disconnect = useCallback(() => {
    wantConnected.current = false; // the operator chose this: never reconnect by ourselves
    engine.current?.stop();
  }, []);

  const value: Ctx = {
    state, error, secure, level, inputs, outputs, inputId, outputId,
    inputMode, perm, notice, autoPending, retrying,
    setInputMode: (m) => { setModeChoice(m); write(MODE_KEY, m); },
    canPickOutput: secure && "setSinkId" in AudioContext.prototype,
    setInputId: (id) => { setInput(id); write(IN_KEY, id); setNotice(null); },
    setOutputId: (id) => { setOutput(id); write(OUT_KEY, id); setNotice(null); },
    connect, disconnect,
  };
  return <AudioContextValue.Provider value={value}>{children}</AudioContextValue.Provider>;
}

export function useAudio(): Ctx {
  const ctx = useContext(AudioContextValue);
  if (!ctx) throw new Error("useAudio outside AudioProvider");
  return ctx;
}
