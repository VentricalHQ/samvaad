import type { LiveEvent } from "@/lib/liveListen";
import type { LabEngine, ListenResult, UnderstandResult } from "@/lib/labs";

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
