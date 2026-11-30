import { humanize } from "@/lib/format";
import type { EvalResult, ObjEntry, ObjKind, VariantStat } from "@/lib/objections";

const TYPE_LABEL: Record<string, string> = {
  think_later: "Think it over (later)",
  ask_family: "Ask family",
  roof_safety: "Roof safety",
  not_interested: "Not interested",
  questions: "Unanswered questions",
};
// Names for the intent types (things a customer says that are not objections). The server can override any name.
const INTENT_LABEL: Record<string, string> = {
  annoyance: "Complaint or annoyance", feedback: "Feedback", hurry: "In a hurry", hold: "Asked to hold",
  callback: "Callback request", dont_know: "Doesn't know", dnc: "Do not call", wrong_person: "Wrong person", repeat: "Asked to repeat",
};
let serverLabels: Record<string, string> = {};
// Called when the library loads: friendly names the server sent (may be empty).
export function setTypeLabels(labels?: Record<string, string>) { serverLabels = labels ?? {}; }
export const typeLabel = (t: string) => serverLabels[t] ?? TYPE_LABEL[t] ?? INTENT_LABEL[t] ?? humanize(t);

export const KINDS: { kind: ObjKind; title: string; hint: string; placeholder: string }[] = [
  { kind: "example", title: "Customer examples", hint: "How customers voice this objection, in their words.", placeholder: "e.g. bahut mehenga lag raha hai" },
  { kind: "negative", title: "Look-alikes (not this objection)", hint: "Sentences that sound similar but are NOT this objection. They teach the bot what to leave alone.", placeholder: "e.g. kitna time lagega install mein?" },
  { kind: "rebuttal", title: "Rebuttals", hint: "What the bot says back. No prices, savings, discounts or subsidy figures.", placeholder: "Write a short reply the bot can say" },
  { kind: "reassure", title: "Second reassurance", hint: "A softer line for when the customer pushes back a second time.", placeholder: "Write a gentler follow-up line" },
];

export type TypeSummary = { type: string; total: number; approved: number; suggested: number };

// Counts per objection type, in the server's display order (types with no entries still appear).
export function summarize(items: readonly ObjEntry[], types: readonly string[]): TypeSummary[] {
  return types.map((type) => {
    const mine = items.filter((i) => i.type === type);
    const suggested = mine.filter((i) => i.status === "suggested").length;
    return { type, total: mine.length, approved: mine.length - suggested, suggested };
  });
}

// Entries of one kind for the selected type: suggestions first (they need a decision), then newest first.
export function entriesFor(items: readonly ObjEntry[], type: string, kind: ObjKind): ObjEntry[] {
  return items
    .filter((i) => i.type === type && i.kind === kind)
    .sort((a, b) => (a.status === b.status ? b.updated_at.localeCompare(a.updated_at) : a.status === "suggested" ? -1 : 1));
}

export const isAllFlows = (flows: readonly string[]) => flows.length === 0 || flows.includes("all");
export const flowLabel = (f: string) => (f === "all" ? "All flows" : humanize(f));
export function flowChips(flows: readonly string[]): string[] {
  return isAllFlows(flows) ? ["All flows"] : flows.map(flowLabel);
}

// Toggle one flow in a selection. "all" is exclusive; choosing nothing means all.
export function toggleFlow(current: readonly string[], flow: string): string[] {
  if (flow === "all") return ["all"];
  const base = current.filter((f) => f !== "all");
  const next = base.includes(flow) ? base.filter((f) => f !== flow) : [...base, flow];
  return next.length === 0 ? ["all"] : next;
}

export const pct = (v: number) => `${Math.round(v * 100)}%`;
// precision/recall are null when a type had no cases to measure.
export const pctOrDash = (v: number | null) => (v === null ? "n/a" : pct(v));

// Weakest recall first, so the types that need more examples are at the top of the test results.
// A type with no measurable recall (null) goes last.
export function perTypeByRecall(r: EvalResult) {
  const key = (t: { recall: number | null }) => (t.recall === null ? 2 : t.recall);
  return [...r.per_type].sort((a, b) => key(a) - key(b) || a.type.localeCompare(b.type));
}

// Mean recall over the types that have one; null if none do.
export function averageRecall(r: EvalResult): number | null {
  const v = r.per_type.map((t) => t.recall).filter((x): x is number => x !== null);
  return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null;
}

export function formatInr(v: number): string {
  return v < 1 ? `₹${v.toFixed(2)}` : `₹${v.toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
}

// ---- source, inbox, groups, tabs ------------------------------------------------------------

export type Src = "seed" | "console" | "ai" | "real_call" | "human_call";
export function sourceOf(e: Pick<ObjEntry, "source" | "created_by">): Src {
  if (e.source) return e.source;
  if (e.created_by === "ai") return "ai";
  if (e.created_by === "console") return "console";
  return "seed";
}
const SOURCE_LABEL: Record<Src, string> = { seed: "Seed", console: "Added by you", ai: "AI suggested", real_call: "From call", human_call: "From human call" };
// A proposed answer someone typed while reviewing a call waits for approval in Review: say so.
export const sourceLabel = (e: Pick<ObjEntry, "source" | "created_by"> & { status?: string }) =>
  sourceOf(e) === "console" && e.status === "suggested" ? "From a review" : SOURCE_LABEL[sourceOf(e)];

// Suggestions waiting for a decision: ones learned from real calls first, then newest first.
// Proposed answers (from a review, a human call or Generate) are here too: Review is the one place to approve.
export function inboxItems(items: readonly ObjEntry[]): ObjEntry[] {
  const rank = (e: ObjEntry) => (sourceOf(e) === "real_call" || sourceOf(e) === "human_call" ? 0 : 1); // learned from a real call, bot or human
  const isAnswer = (e: ObjEntry) => e.kind === "rebuttal" || e.kind === "reassure";
  return items
    .filter((e) => e.status === "suggested" && (sourceOf(e) !== "console" || isAnswer(e)))
    .sort((a, b) => rank(a) - rank(b) || b.updated_at.localeCompare(a.updated_at));
}

export const OBJECTION_TYPES = ["price", "monsoon", "maintenance", "roof_safety", "think_later", "ask_family", "competitor", "trust", "not_interested"];

export const INTENT_TYPES = Object.keys(INTENT_LABEL);

// Three groups: the nine objections, the intents, and everything else (the Q&A topics). The server's own grouping
// wins when it sends one; otherwise the known ids decide.
export function groupTypes(types: readonly string[], groups?: { objections: string[]; intents: string[]; questions: string[] }): { objections: string[]; intents: string[]; questions: string[] } {
  if (groups) {
    const have = new Set(types);
    const placed = new Set([...groups.objections, ...groups.intents, ...groups.questions]);
    return {
      objections: groups.objections.filter((t) => have.has(t)),
      intents: groups.intents.filter((t) => have.has(t)),
      questions: [...groups.questions.filter((t) => have.has(t)), ...types.filter((t) => !placed.has(t))],
    };
  }
  return {
    objections: types.filter((t) => OBJECTION_TYPES.includes(t)),
    intents: types.filter((t) => INTENT_TYPES.includes(t)),
    questions: types.filter((t) => !OBJECTION_TYPES.includes(t) && !INTENT_TYPES.includes(t)),
  };
}

// Tabs for a type. The Q&A bank has two: what customers ask, and the answers.
export function tabsFor(type: string) {
  if (OBJECTION_TYPES.includes(type) || INTENT_TYPES.includes(type)) return KINDS;
  return [
    { kind: "example" as ObjKind, title: "Customer questions", hint: "Questions customers ask, in their words.", placeholder: "e.g. panel kitne saal chalte hain?" },
    { kind: "rebuttal" as ObjKind, title: "Answer", hint: "What the bot answers. One approved answer per topic; no prices, savings, discounts or subsidy figures.", placeholder: "Write a short answer the bot can say" },
  ];
}

// ---- rebuttal stats -------------------------------------------------------------------------

export const MIN_USES = 10; // under this, a variant has not been used enough to judge

export type VariantRow = { id: string; shown: number; recovered: number | null; booked: number | null; enough: boolean; weakest: boolean };

// Shown, Recovered % and Booked % per variant, greyed out (enough=false) under MIN_USES. The weakest variant
// with enough data (lowest recovered %, then lowest booked %) is flagged, but only when at least two can be compared.
export function variantRows(stats: readonly VariantStat[], ids: readonly string[]): Record<string, VariantRow> {
  const by = new Map(stats.map((s) => [s.id, s]));
  const rows: Record<string, VariantRow> = {};
  for (const id of ids) {
    const s = by.get(id) ?? { id, shown: 0, recovered: 0, booked: 0 };
    const enough = s.shown >= MIN_USES;
    rows[id] = { id, shown: s.shown, recovered: s.shown ? s.recovered / s.shown : null, booked: s.shown ? s.booked / s.shown : null, enough, weakest: false };
  }
  const ranked = Object.values(rows).filter((r) => r.enough);
  if (ranked.length >= 2) {
    const worst = ranked.reduce((a, b) => (b.recovered! < a.recovered! || (b.recovered === a.recovered && b.booked! < a.booked!) ? b : a));
    rows[worst.id].weakest = true;
  }
  return rows;
}

// ---- search highlight -----------------------------------------------------------------------

export type Segment = { text: string; hit: boolean };

// Split text into plain and highlighted pieces. Uses the server's character ranges when it sends them,
// otherwise highlights the typed words (case-insensitive, words of 2+ letters).
export function highlightSegments(text: string, query: string, ranges?: readonly [number, number][]): Segment[] {
  let spans: [number, number][] = [];
  if (ranges && ranges.length) {
    spans = ranges.filter(([s, e]) => s >= 0 && e > s && s < text.length).map(([s, e]) => [s, Math.min(e, text.length)]);
  } else {
    const words = query.toLowerCase().split(/\s+/).filter((w) => w.length >= 2);
    const lower = text.toLowerCase();
    for (const w of words) {
      let i = lower.indexOf(w);
      while (i !== -1) { spans.push([i, i + w.length]); i = lower.indexOf(w, i + w.length); }
    }
  }
  spans.sort((a, b) => a[0] - b[0]);
  const merged: [number, number][] = [];
  for (const sp of spans) {
    const last = merged[merged.length - 1];
    if (last && sp[0] <= last[1]) last[1] = Math.max(last[1], sp[1]);
    else merged.push([sp[0], sp[1]]);
  }
  const out: Segment[] = [];
  let at = 0;
  for (const [s, e] of merged) {
    if (s > at) out.push({ text: text.slice(at, s), hit: false });
    out.push({ text: text.slice(s, e), hit: true });
    at = e;
  }
  if (at < text.length) out.push({ text: text.slice(at), hit: false });
  return out.length ? out : [{ text, hit: false }];
}
