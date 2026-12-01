import type { LabEngine, ListenResult } from "@/lib/labs";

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
