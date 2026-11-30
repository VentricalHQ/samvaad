// What happens between "Start call" and the first words, seen from the browser. The server sends no step events, so the steps come from
// signals the console already gets: the POST /api/calls answer, the call.started event, the first bot turn and the first audio chunk.
// Each step is timed and logged to the console, so what is slow can be read off a real call.
export type MarkKey = "click" | "posted" | "started" | "firstTurn" | "firstAudio";
export type Marks = Partial<Record<MarkKey, number>>; // performance.now() when each happened
export type Snap = { active: boolean; name: string; error: string | null; marks: Marks; retry: (() => void) | null };

export const SLOW_MS = 10_000; // after this with no first words, offer Retry

const IDLE: Snap = { active: false, name: "", error: null, marks: {}, retry: null };
let snap: Snap = IDLE;
let cancelled = false;
const listeners = new Set<() => void>();
const set = (s: Snap) => { snap = s; listeners.forEach((l) => l()); };

export const subscribe = (l: () => void) => { listeners.add(l); return () => { listeners.delete(l); }; };
export const getSnap = () => snap;

export type Step = { id: "prepare" | "audio" | "dial"; label: string; done: boolean };
// The visible steps, in order: the first one not done is the one in progress.
export function steps(m: Marks, audioOk: boolean): Step[] {
  return [
    { id: "prepare", label: "Preparing the voice", done: m.posted !== undefined || m.started !== undefined },
    { id: "audio", label: "Connecting audio", done: audioOk },
    { id: "dial", label: "Dialling", done: m.firstTurn !== undefined || m.firstAudio !== undefined },
  ];
}

// Milliseconds spent in each stage, for the log: click to the server's answer, to call.started, to the first bot turn, to the first audio chunk.
export function timings(m: Marks): Record<string, number> {
  const out: Record<string, number> = {};
  const seq: [MarkKey, string][] = [["click", "click"], ["posted", "POST /api/calls answered"], ["started", "call.started event"], ["firstTurn", "first bot turn"], ["firstAudio", "first audio chunk"]];
  let last = m.click;
  for (const [k, label] of seq.slice(1)) {
    const at = m[k];
    if (at === undefined || last === undefined) continue;
    out[label] = Math.round(at - last);
    last = at;
  }
  if (m.click !== undefined) { const end = m.firstAudio ?? m.firstTurn; if (end !== undefined) out["total to first words"] = Math.round(end - m.click); }
  return out;
}

export const callStart = {
  begin(name: string, retry: () => void, at = performance.now()) {
    cancelled = false;
    set({ active: true, name, error: null, marks: { click: at }, retry });
  },
  // Records a moment the first time it happens, while a start is in progress. The first words end the start and log the timings.
  mark(k: MarkKey, at = performance.now()) {
    if (!snap.active || snap.marks[k] !== undefined) return;
    const marks = { ...snap.marks, [k]: at };
    if (k === "firstTurn" || k === "firstAudio") {
      console.info("[call start] ms per stage", timings(marks));
      set({ ...snap, marks, active: false });
    } else set({ ...snap, marks });
  },
  fail(error: string) { if (snap.active && !cancelled) set({ ...snap, active: false, error }); },
  // The operator gave up. If the server's answer is still on its way, whoever sent the request checks wasCancelled() and stops the call.
  cancel() { cancelled = true; set(IDLE); },
  wasCancelled: () => cancelled,
  clear() { set(IDLE); },
};
