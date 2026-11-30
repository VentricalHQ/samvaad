import type { CallSummary, ConvMode, Turn } from "@/lib/types";

// ---- list filters -----------------------------------------------------------------------------

export type Range = "all" | "today" | "7d" | "30d";
export type ScoreBand = "any" | "low" | "mid" | "high";
export type Caller = "any" | "bot" | "human";
export type HistoryFilters = {
  q: string;
  caller: Caller; // calls the bot made, uploaded human calls, or both
  outcomes: string[]; // raw outcome names; "other" = anything that is not one of the four main ones
  modes: ConvMode[];
  range: Range;
  hasSuggestions: boolean;
  score: ScoreBand;
};
export const EMPTY_FILTERS: HistoryFilters = { q: "", caller: "any", outcomes: [], modes: [], range: "all", hasSuggestions: false, score: "any" };

export const MAIN_OUTCOMES = ["qualified", "not_qualified", "callback", "handover"] as const;
export const SCORE_BANDS: { band: ScoreBand; label: string }[] = [
  { band: "any", label: "Any score" }, { band: "low", label: "Under 40" }, { band: "mid", label: "40 to 69" }, { band: "high", label: "70 and up" },
];

const inBand = (s: number | null, band: ScoreBand) =>
  band === "any" || (s !== null && (band === "low" ? s < 40 : band === "mid" ? s >= 40 && s < 70 : s >= 70));

// Filter the call list. `suggestions(id)` is how many library entries came from that call; `nowSec` is injected
// so "today / last 7 days" can be tested.
export function filterCalls(rows: readonly CallSummary[], f: HistoryFilters, suggestions: (id: string) => number, nowSec: number): CallSummary[] {
  const q = f.q.trim().toLowerCase();
  const startOfDay = new Date(nowSec * 1000).setHours(0, 0, 0, 0) / 1000;
  const since = f.range === "today" ? startOfDay : f.range === "7d" ? nowSec - 7 * 86400 : f.range === "30d" ? nowSec - 30 * 86400 : -Infinity;
  return rows.filter((r) => {
    if (q && !r.name.toLowerCase().includes(q) && !r.id.toLowerCase().includes(q)) return false;
    if (f.caller === "human" && !r.human) return false;
    if (f.caller === "bot" && r.human) return false;
    if (f.outcomes.length) {
      const key = (MAIN_OUTCOMES as readonly string[]).includes(r.outcome ?? "") ? (r.outcome as string) : "other";
      if (!f.outcomes.includes(key)) return false;
    }
    if (f.modes.length && !f.modes.includes(r.mode ?? "script")) return false;
    if (r.started_at < since) return false;
    if (f.hasSuggestions && suggestions(r.id) <= 0) return false;
    return inBand(r.score, f.score);
  });
}

export function activeFilterCount(f: HistoryFilters): number {
  return (f.q.trim() ? 1 : 0) + (f.caller !== "any" ? 1 : 0) + f.outcomes.length + f.modes.length + (f.range !== "all" ? 1 : 0) + (f.hasSuggestions ? 1 : 0) + (f.score !== "any" ? 1 : 0);
}

// ---- durations --------------------------------------------------------------------------------

export function durationSeconds(startedAt: number, endedAt: number | null | undefined): number | null {
  return endedAt == null || endedAt < startedAt ? null : Math.round(endedAt - startedAt);
}

export function formatDuration(s: number | null): string {
  if (s === null) return "—";
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  return `${m}m ${String(s % 60).padStart(2, "0")}s`;
}

// ---- audio sync -------------------------------------------------------------------------------

// Seconds into the recording at which each turn starts (the recording begins with the call).
export function turnOffsets(turns: readonly Pick<Turn, "at">[], startedAt: number): number[] {
  return turns.map((t) => Math.max(0, t.at - startedAt));
}

// The turn being spoken at `t` seconds: the last one that has started. null before the first turn.
export function currentTurnIndex(offsets: readonly number[], t: number): number | null {
  let found: number | null = null;
  for (let i = 0; i < offsets.length; i++) if (offsets[i] <= t + 0.05) found = i;
  return found;
}

// ---- what happened in the call ----------------------------------------------------------------

export type Moment = { turn_index: number; kind: "objection" | "question"; detected: string; rebuttal_line_id: string | null; text: string };

// Customer turns the controller took for an objection or a question, and the bot line that answered each.
// Used when the server has no per-call learning data yet.
export function momentsFromTurns(turns: readonly Pick<Turn, "speaker" | "intent" | "detected" | "line_id" | "text">[]): Moment[] {
  const out: Moment[] = [];
  turns.forEach((t, i) => {
    if (t.speaker !== "customer") return;
    const kind = t.intent === "objection" ? "objection" : t.intent === "question" ? "question" : null;
    if (!kind) return;
    const reply = turns.slice(i + 1).find((x) => x.speaker === "bot");
    out.push({ turn_index: i, kind, detected: t.detected ?? "unknown", rebuttal_line_id: reply?.line_id ?? null, text: t.text });
  });
  return out;
}

export type Timing = { perTurn: { index: number; ms: number }[]; avg: number; p90: number; max: number };

// How long the bot took to start replying, for each bot turn that has a measurement.
export function timingStats(turns: readonly Pick<Turn, "speaker" | "latency_ms">[]): Timing | null {
  const perTurn = turns.flatMap((t, index) => (t.speaker === "bot" && t.latency_ms != null ? [{ index, ms: t.latency_ms }] : []));
  if (perTurn.length === 0) return null;
  const sorted = perTurn.map((p) => p.ms).sort((a, b) => a - b);
  return {
    perTurn,
    avg: Math.round(sorted.reduce((a, b) => a + b, 0) / sorted.length),
    p90: sorted[Math.min(sorted.length - 1, Math.ceil(sorted.length * 0.9) - 1)],
    max: sorted[sorted.length - 1],
  };
}
