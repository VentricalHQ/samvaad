import type { Change, EditProblem, ScriptLine, VersionMeta } from "@/lib/script";

export const MAX_WORDS = 20;
export const MAX_PER_MOOD = 3;

const MOOD_LABEL: Record<string, string> = { normal: "Normal", empathetic: "Empathetic", brisk: "Brisk", continue: "Continue" };
export const moodLabel = (m: string) => MOOD_LABEL[m] ?? m.charAt(0).toUpperCase() + m.slice(1).replace(/_/g, " ");
const MOOD_ORDER = ["normal", "empathetic", "brisk", "continue"];
export const sortMoods = (moods: string[]) => [...moods].sort((a, b) => (MOOD_ORDER.indexOf(a) + 1 || 99) - (MOOD_ORDER.indexOf(b) + 1 || 99) || a.localeCompare(b));

const STAGE_LABEL: Record<string, string> = {
  identity: "Identity check", opening: "Opening", interest: "Interest", pitch: "Pitch", bill: "Electricity bill", meter: "Meter", roof: "Roof",
  property: "Property", noc: "NOC", name_match: "Name match", location: "Location", discom: "Discom", timeline: "Timeline", finance: "Finance",
  slot: "Visit slot", close: "Close", callback: "Callback", objections: "Objection replies", faq: "Q&A answers", hold: "Hold", acks: "Acknowledgements",
  closings: "Closings", other: "Other",
};
export const stageName = (s: string) => STAGE_LABEL[s] ?? s.charAt(0).toUpperCase() + s.slice(1).replace(/_/g, " ");

// "Namaste {name}" -> text and placeholder parts, so placeholders can be highlighted.
// A gender slot "{g:सकती|सकता}" has its feminine and masculine word: `slot` is [feminine, masculine].
export type Part = { text: string; ph: boolean; slot?: [string, string] };
export function splitPlaceholders(text: string): Part[] {
  const out: Part[] = [];
  let last = 0;
  for (const m of text.matchAll(/\{\w+\}|\{g:([^|{}]*)\|([^|{}]*)\}/g)) {
    if (m.index! > last) out.push({ text: text.slice(last, m.index), ph: false });
    out.push(m[1] !== undefined ? { text: m[0], ph: false, slot: [m[1], m[2]] } : { text: m[0], ph: true });
    last = m.index! + m[0].length;
  }
  if (last < text.length) out.push({ text: text.slice(last), ph: false });
  return out;
}

// The line as one persona says it: each slot becomes that persona's word. "both" leaves the slots.
export const forGender = (text: string, g: "f" | "m"): string => splitPlaceholders(text).map((p) => (p.slot ? p.slot[g === "f" ? 0 : 1] : p.text)).join("");

export const wordCount = (t: string) => t.trim().split(/\s+/).filter(Boolean).length;
const phsOf = (t: string) => new Set([...t.matchAll(/\{(\w+)\}/g)].map((m) => m[1]));

// Checks the browser can do while typing. Claims, gender and conversion are the server's call, and show on save.
export function localProblems(line: Pick<ScriptLine, "placeholders">, text: string): string[] {
  const out: string[] = [];
  if (!text.trim()) return ["the text is empty"];
  const have = phsOf(text);
  const missing = line.placeholders.filter((p) => !have.has(p));
  if (missing.length) out.push(`placeholders missing: ${missing.map((p) => `{${p}}`).join(" ")}`);
  const n = wordCount(text);
  if (n > MAX_WORDS) out.push(`too long: ${n} words (at most ${MAX_WORDS})`);
  return out;
}

export type Chip = { label: string; tone: "danger" | "warning" };
// The server's reasons are sentences; a short chip names each one, as on Review.
export function chipOf(reason: string): Chip {
  const r = reason.toLowerCase();
  if (r.startsWith("placeholders missing") || r.startsWith("placeholder")) return { label: "Placeholder", tone: "danger" };
  if (r.startsWith("claim check")) return { label: "Claim", tone: "danger" };
  if (r.startsWith("too long")) return { label: "Length", tone: "warning" };
  if (r.includes("feminine") || r.includes("gender")) return { label: "Check gender", tone: "warning" };
  if (r.includes("locked")) return { label: "Locked", tone: "danger" };
  if (r.includes("could not be converted")) return { label: "Not converted", tone: "danger" };
  if (r.includes("unchanged")) return { label: "Unchanged", tone: "warning" };
  if (r.includes("empty")) return { label: "Empty", tone: "danger" };
  return { label: "Check", tone: "danger" };
}

// Edits are kept as whole arrays per line and mood. The save turns the difference into the server's ops:
// set where text changed, add for new variants, remove (highest index first) for dropped ones.
export type Edits = Record<string, Record<string, string[]>>;

export function changesFor(lines: ScriptLine[], edits: Edits): Change[] {
  const out: Change[] = [];
  for (const line of lines) {
    for (const [mood, now] of Object.entries(edits[line.id] ?? {})) {
      const was = line.variants[mood] ?? [];
      for (let i = 0; i < Math.min(was.length, now.length); i++) if (was[i] !== now[i]) out.push({ line_id: line.id, mood, op: "set", index: i, text: now[i] });
      for (let i = was.length; i < now.length; i++) out.push({ line_id: line.id, mood, op: "add", text: now[i] });
      for (let i = was.length - 1; i >= now.length; i--) out.push({ line_id: line.id, mood, op: "remove", index: i });
    }
  }
  return out;
}

export const touchesLocked = (lines: ScriptLine[], changes: Change[]) => changes.some((c) => lines.find((l) => l.id === c.line_id)?.locked);

// What a mood shows now: the draft if there is one, else the saved texts.
export const textsOf = (line: ScriptLine, edits: Edits, mood: string) => edits[line.id]?.[mood] ?? line.variants[mood] ?? [];

// Drop edits that came back to the saved text, so "N unsaved" is honest.
export function setEdit(edits: Edits, line: ScriptLine, mood: string, texts: string[]): Edits {
  const same = JSON.stringify(texts) === JSON.stringify(line.variants[mood] ?? []);
  const lineEdits = { ...(edits[line.id] ?? {}) };
  if (same) delete lineEdits[mood]; else lineEdits[mood] = texts;
  const next = { ...edits };
  if (Object.keys(lineEdits).length) next[line.id] = lineEdits; else delete next[line.id];
  return next;
}

export const problemFor = (problems: EditProblem[], lineId: string, mood: string, index: number) =>
  problems.filter((p) => p.line_id === lineId && p.mood === mood && p.index === index).flatMap((p) => p.reasons);

export function whenText(t: string | number): string {
  const d = new Date(typeof t === "number" ? t * 1000 : t);
  return Number.isNaN(d.getTime()) ? String(t) : d.toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
}

// "Diff" rows come as "mood: text".
export function splitVariant(s: string): { mood: string; text: string } {
  const i = s.indexOf(": ");
  return i > 0 && /^\w+$/.test(s.slice(0, i)) ? { mood: s.slice(0, i), text: s.slice(i + 2) } : { mood: "", text: s };
}

export const liveOf = (vs: VersionMeta[]) => vs.find((v) => v.is_live);
