import type { LiveEvent } from "@/lib/liveListen";
import type { LabEngine, ListenResult, StageId, StageResult, StageStatus, UnderstandResult } from "@/lib/labs";

export const fmtMs = (ms: number | null | undefined): string => (ms == null ? "n/a" : ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${Math.round(ms)} ms`);

// Two transcripts "agree" when they match once case, spaces and punctuation are ignored.
const flat = (s: string) => s.toLowerCase().replace(/[\s।,.?!'’"\-:;()]+/g, "");
export function allAgree(results: ListenResult[]): boolean {
  const texts = results.filter((r) => r.ok).map((r) => flat(r.text ?? ""));
  return texts.length > 1 && texts.every((t) => t === texts[0]);
}

// Which of the picked engines cost money.
export const paidPicked = (engines: LabEngine[], picked: string[]): LabEngine[] => engines.filter((e) => e.paid && picked.includes(e.id));

// The server's "costs about Rs 0.06" message, so the page can show the figure beside the confirm button.
export function costFromMessage(message: string): string | null {
  const m = /Rs (\d+(?:\.\d+)?)/.exec(message);
  return m ? m[1] : null;
}

export const confidenceNote = (c?: { mean: number; min: number }): string | null => (c ? `confidence ${Math.round(c.mean * 100)}% (weakest word ${Math.round(c.min * 100)}%)` : null);

// What the live panel shows: the finished sentences, the one still being heard, and whether speech is going on.
export type LiveState = { finals: string[]; partial: string; speaking: boolean; error: string | null; done: boolean };
export const emptyLive: LiveState = { finals: [], partial: "", speaking: false, error: null, done: false };
export function applyLive(s: LiveState, e: LiveEvent): LiveState {
  switch (e.event) {
    case "speech_start": return { ...s, speaking: true };
    case "speech_end": return { ...s, speaking: false };
    case "partial": return { ...s, partial: e.text ?? "" };
    case "final": return { ...s, partial: "", finals: e.text?.trim() ? [...s.finals, e.text.trim()] : s.finals };
    case "error": return { ...s, error: e.message ?? "The live listener had a problem." };
    case "done": return { ...s, speaking: false, done: true };
  }
}
export const liveText = (s: LiveState): string => [...s.finals, s.partial].filter(Boolean).join(" ");

export const pct = (x: number): string => `${Math.round(x * 100)}%`;

// Does Samjho agree with the deterministic rules about the same line? The rules answer at any stage (global) or for the stage asked.
export function rulesAgreement(r: UnderstandResult): "agree" | "differ" | "silent" {
  const said = [r.rules.global, r.rules.stage?.intent].filter((x): x is string => !!x && x !== "answer" && x !== "other");
  if (said.length === 0) return "silent";
  return r.intent && said.includes(r.intent) ? "agree" : "differ";
}

// ---- the pipeline: every stage a customer's words pass through, in order ----

export type StageSpec = { id: StageId; title: string; component: string; role: string; takes: string; gives: string };
export const PIPELINE_STAGES: StageSpec[] = [
  { id: "input", title: "Customer says", component: "You", role: "Speak into the microphone, or type what a customer would say.", takes: "Voice or text", gives: "Audio or text" },
  { id: "listen", title: "Listen", component: "Samvaad Suno", role: "Turns the audio into words. Skipped when you type.", takes: "Audio", gives: "Text and a confidence" },
  { id: "understand", title: "Understand", component: "Samvaad Samjho + rules", role: "Reads what the customer meant: the model and the fixed rules, side by side.", takes: "Text, call stage", gives: "A label (price, callback, ...) and confidence" },
  { id: "decide", title: "Decide", component: "Call controller", role: "Applies the call's gates in code and works out what must be said and what comes next.", takes: "The reading, the call so far", gives: "What to say, the next stage, candidate lines" },
  { id: "choose", title: "Choose", component: "Samvaad Chuno", role: "Picks the best approved line among the candidates the controller offers.", takes: "Candidate lines, the label", gives: "The chosen line, or the controller's own pick" },
  { id: "write", title: "Write", component: "Samvaad Likho", role: "Optionally words the reply, checked against the rules. A failed check falls back to the approved line.", takes: "What to say, the call so far", gives: "The reply text" },
  { id: "speak", title: "Speak", component: "Samvaad Bolo", role: "Turns the reply into a voice. Planned: for now the reply is shown as text.", takes: "The reply text", gives: "Audio" },
];

// Instruction-led mode: no script, so the controller becomes the rules in code, the chooser has nothing to choose, and the writer is the one that talks.
export const AGENT_STAGES: StageSpec[] = PIPELINE_STAGES.map((s): StageSpec => s.id === "decide"
  ? { ...s, title: "Policy", component: "Rules in code", role: "The rules that are never up to a model: do-not-call, saying it is an AI, the recording notice, and the gates that decide whether a lead qualifies.", takes: "The customer's words, what they have told us", gives: "A rule's answer, or a pass to the model" }
  : s.id === "choose"
    ? { ...s, role: "Not used here: there is no script to choose lines from.", takes: "Nothing", gives: "Nothing" }
    : s.id === "write"
      ? { ...s, title: "Converse", component: "Language model (Sarvam, for now)", role: "Holds the conversation from the written instruction and the approved facts. Every reply is checked, retried once, then replaced by a safe line.", takes: "Instruction, facts, the call so far", gives: "The reply, what it learned, and the facts it used" }
      : s);
export const stagesFor = (mode: "script" | "agent"): StageSpec[] => (mode === "agent" ? AGENT_STAGES : PIPELINE_STAGES);

export const STATUS_LABEL: Record<StageStatus, string> = { ran: "ran", skipped: "skipped", fallback: "fell back", planned: "planned", error: "error" };
export const stageTone = (s: StageStatus): "success" | "neutral" | "warning" | "danger" => (s === "ran" ? "success" : s === "fallback" ? "warning" : s === "error" ? "danger" : "neutral");

// How much of the total time each stage took, as whole percentages, for the timing bar. Stages without a time take no share.
export function timeShares(stages: StageResult[]): { id: StageId; ms: number; pct: number }[] {
  const timed = stages.filter((s) => s.ms != null && s.ms > 0);
  const total = timed.reduce((a, s) => a + (s.ms ?? 0), 0);
  return total === 0 ? [] : timed.map((s) => ({ id: s.id, ms: s.ms ?? 0, pct: Math.max(1, Math.round(((s.ms ?? 0) / total) * 100)) }));
}
