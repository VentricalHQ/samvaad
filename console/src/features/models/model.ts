import type { Tone } from "@/design-system";

export const DASH = "—";
export const pctText = (v: number | null | undefined) => (v == null || Number.isNaN(v) ? DASH : `${(v * 100).toFixed(1)}%`);
export const msText = (v: number | null | undefined) => (v == null ? DASH : `${Math.round(v)} ms`);
export const numText = (v: number | null | undefined) => (v == null ? DASH : v.toLocaleString("en-IN"));

// A change in a 0-1 score, in percentage points: "+1.2 pts". Zero is shown plainly, a missing one as a dash.
export function deltaText(d: number | null | undefined): string {
  if (d == null || Number.isNaN(d)) return DASH;
  const pts = Math.round(d * 1000) / 10;
  return pts === 0 ? "0.0 pts" : `${pts > 0 ? "+" : "−"}${Math.abs(pts).toFixed(1)} pts`;
}
export const deltaTone = (d: number | null | undefined): Tone => (d == null || Math.abs(d) < 0.0005 ? "neutral" : d > 0 ? "success" : "danger");

// The lifecycle of a script or model version. Anything else (an older server's "trained") is not a lifecycle and shows no badge.
export type Lifecycle = { label: string; tone: Tone; muted: boolean };
const LIFECYCLE: Record<string, Lifecycle> = {
  stable: { label: "stable", tone: "success", muted: false },
  candidate: { label: "candidate", tone: "warning", muted: false },
  experimental: { label: "experimental", tone: "neutral", muted: false },
  draft: { label: "draft", tone: "neutral", muted: false },
  deprecated: { label: "deprecated", tone: "neutral", muted: true },
};
export const lifecycleOf = (status: string | null | undefined): Lifecycle | null => (status ? LIFECYCLE[status.toLowerCase()] ?? null : null);
export const isStable = (status: string | null | undefined) => status?.toLowerCase() === "stable";

const BENCH_LABEL: Record<string, string> = { real_bot_calls: "Real bot calls", corpus_test: "Corpus test", gold: "Gold set" };
export const benchLabel = (k: string) => BENCH_LABEL[k] ?? k.charAt(0).toUpperCase() + k.slice(1).replace(/_/g, " ");

const BUMP_TONE: Record<string, Tone> = { major: "danger", minor: "info", patch: "neutral", initial: "neutral" };
export const bumpTone = (b: string | null): Tone => (b ? BUMP_TONE[b] ?? "neutral" : "neutral");

export function dateText(iso: string | null | undefined): string {
  if (!iso) return DASH;
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
}

// Per-class changes, biggest drop first, so what got worse is at the top.
export function classChanges(deltas: Record<string, number> | undefined): [string, number][] {
  return Object.entries(deltas ?? {}).sort((a, b) => a[1] - b[1] || a[0].localeCompare(b[0]));
}

// The data diff's sources are lists of {name, rows} (or plain names); show each as "name (rows)".
export function sourceItems(v: unknown): string[] {
  if (!Array.isArray(v)) return [];
  return v.map((x) => (x && typeof x === "object" ? `${(x as { name?: string }).name ?? "?"}${(x as { rows?: number }).rows != null ? ` (${(x as { rows: number }).rows.toLocaleString("en-IN")})` : ""}` : String(x)));
}

// ---- tolerant readers: real records vary, and a surprise must never blank the page ----

// Any value as short text: a string as is, a number or flag as text, an object as "key value · key value".
export function text(v: unknown): string | null {
  if (v == null || v === "") return null;
  if (typeof v === "string") return v;
  if (typeof v === "number" || typeof v === "boolean") return String(v);
  if (Array.isArray(v)) return v.map((x) => text(x) ?? "").filter(Boolean).join(", ") || null;
  if (typeof v === "object") return Object.entries(v as Record<string, unknown>).map(([k, x]) => `${k.replace(/_/g, " ")} ${text(x) ?? DASH}`).join(" · ") || null;
  return null;
}

// The data sources as {name, rows} items, or the server's note when it only has a sentence ("UNKNOWN: ...").
export function sourcesOf(v: unknown): { items: { name: string; rows: number | null }[]; note: string | null } {
  if (Array.isArray(v)) return { items: v.map((s) => ({ name: text((s as { name?: unknown })?.name) ?? text(s) ?? "?", rows: typeof (s as { rows?: unknown })?.rows === "number" ? (s as { rows: number }).rows : null })), note: null };
  return { items: [], note: text(v) };
}

const list = (v: unknown): string[] => (Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : []);

// "Hindi (Devanagari), Romanised Hindi" per group, using the server's display names.
export function languageGroups(l: { supported?: unknown; partial?: unknown; unsupported?: unknown; names?: unknown } | null | undefined): { label: string; tone: "success" | "warning" | "danger"; items: string[] }[] {
  if (!l || typeof l !== "object") return [];
  const names = (l.names && typeof l.names === "object" ? l.names : {}) as Record<string, unknown>;
  const nm = (c: string) => (typeof names[c] === "string" ? (names[c] as string) : c);
  return ([["Works", "success", l.supported], ["Partly", "warning", l.partial], ["Not supported", "danger", l.unsupported]] as const)
    .map(([label, tone, v]) => ({ label, tone, items: list(v).map(nm) })).filter((g) => g.items.length);
}

// ---- plain language for the reason line and the languages tile ----

// The server's reason for a version can be internal ("assigned by hand (history): ..."). Say what it means; keep the original for a tooltip.
export function plainReason(m: { bump?: string | null; bump_reason?: string | null; note?: string | null }, name: string): { text: string; original: string | null } {
  const original = text(m.bump_reason) ?? text(m.note);
  if (m.bump === "initial") return { text: `First ${name} release`, original };
  if (original && /assigned by hand|\(history\)/i.test(original)) return { text: "Earlier version, numbered afterwards", original };
  return { text: original ?? "", original: null };
}

const LANG_SHORT: Record<string, string> = { hi: "Hindi", "hi-Latn": "Hinglish", "hi-en": "Hindi-English", en: "English", mr: "Marathi", other: "Other" };
const shortLang = (code: string, names?: Record<string, unknown>) => LANG_SHORT[code] ?? (typeof names?.[code] === "string" ? (names[code] as string) : code);

// "Hindi · Hinglish · Hindi-English" and "English: partial": the languages tile in a few words.
export function languageSummary(l: { supported?: unknown; partial?: unknown; names?: unknown } | null | undefined): { main: string; sub: string } | null {
  if (!l || typeof l !== "object") return null;
  const names = (l.names && typeof l.names === "object" ? l.names : {}) as Record<string, unknown>;
  const ok = list(l.supported).map((c) => shortLang(c, names)), part = list(l.partial).map((c) => `${shortLang(c, names)}: partial`);
  if (!ok.length && !part.length) return null;
  return { main: ok.join(" · ") || DASH, sub: part.join(" · ") };
}

// The pipeline in call order: what each part does and what it is called. Bolo is planned, so a release may not have it.
export const STAGES = [
  { family: "suno", stage: "Listen", name: "Suno" },
  { family: "intent", stage: "Understand", name: "Samjho" },
  { family: "reply-chooser", stage: "Choose", name: "Chuno" },
  { family: "reply-writer", stage: "Write", name: "Likho" },
  { family: "bolo", stage: "Speak", name: "Bolo" },
] as const;

// Each stage with the release's component for it (null when the release has none).
export function pipelineStages<C extends { family: string }>(components: C[] | null | undefined) {
  return STAGES.map((s) => ({ ...s, component: (components ?? []).find((c) => c.family === s.family) ?? null }));
}

// Items in the order given, split into runs of the same month: "December 2026". An item with no date goes in "Undated".
export function monthGroups<T>(items: T[], dateOf: (t: T) => string | null | undefined): { label: string; items: T[] }[] {
  const out: { label: string; items: T[] }[] = [];
  for (const it of items) {
    const d = dateOf(it) ? new Date(dateOf(it) as string) : null;
    const label = d && !Number.isNaN(d.getTime()) ? d.toLocaleDateString("en-GB", { month: "long", year: "numeric" }) : "Undated";
    const last = out[out.length - 1];
    if (last?.label === label) last.items.push(it);
    else out.push({ label, items: [it] });
  }
  return out;
}

// The search box: a version number, a status, or a word from the note.
export const matchesSearch = (m: { version: string; status?: string | null; note?: string | null; bump_reason?: string | null }, q: string): boolean => {
  const s = q.trim().toLowerCase();
  return !s || [m.version, m.status, m.note, m.bump_reason].some((x) => (x ?? "").toLowerCase().includes(s));
};
