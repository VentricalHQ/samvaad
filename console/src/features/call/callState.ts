import type { ConvMode, Outcome, SavedCall, ServerEvent, StageStatus, Turn } from "@/lib/types";

// Fallback only: the console takes the real order from /api/health (`stages`), which follows the
// controller. Used until health loads or if an older server doesn't send it.
export const DEFAULT_STAGES: readonly string[] = [
  "opening", "interest", "pitch", "bill", "meter", "roof_type", "roof_pipe", "roof_area",
  "property", "noc", "name_match", "location", "discom", "timeline", "finance", "slot",
  "close", "callback_time",
];

// Fallback for the optional stages (captured only if the customer volunteers them, never asked on their own).
// The console takes the real list from /api/health (`optional_stages`) when the server sends it.
export const DEFAULT_OPTIONAL_STAGES: readonly string[] = ["name_match", "discom", "timeline", "finance"];

export type CallState = {
  callId: string | null;
  leadName: string | null;
  mode: ConvMode | null; // from call.started; null for servers that don't send it
  started: boolean;
  handover: boolean;
  ended: boolean;
  turns: Turn[];
  partial: string;
  stages: Record<string, StageStatus>;
  fields: Record<string, unknown>;
  flags: string[];
  sentiment: string | null;
  latencies: Record<number, number>;
  outcome: Outcome | null;
  errors: string[]; // every distinct error event of this call, in order
  startedAtMs: number | null; // client clock: when this console saw call.started (drives the timer)
  endedAtMs: number | null;
  dismissed: string[]; // calls the user moved on from ("Next call"): the server replays them on every reconnect, so they are ignored
  ignoring: boolean; // a dismissed call's replay is going by: drop its events
};

export const initialCallState: CallState = {
  callId: null, leadName: null, mode: null, started: false, handover: false, ended: false, turns: [],
  partial: "", stages: {}, fields: {}, flags: [], sentiment: null, latencies: {},
  outcome: null, errors: [], startedAtMs: null, endedAtMs: null, dismissed: [], ignoring: false,
};

export type CallStatus = "idle" | "on_call" | "handover" | "ended";

export function statusOf(s: CallState): CallStatus {
  if (!s.started) return "idle";
  if (s.ended) return "ended"; // wins over handover: a handed-over call that has ended is not live
  return s.handover ? "handover" : "on_call";
}

// `reset` is the console's own action ("Next call"); everything else is a server event.
export type CallAction = ServerEvent | { type: "reset" };

export function callReducer(s: CallState, ev: CallAction): CallState {
  // Events carry no call id except call.started, so after a dismissed call.started the rest of its replay is dropped until the next call starts.
  if (s.ignoring && ev.type !== "call.started" && ev.type !== "reset" && ev.type !== "learning" && ev.type !== "human_call") return s;
  switch (ev.type) {
    case "reset":
      return { ...initialCallState, dismissed: s.callId && !s.dismissed.includes(s.callId) ? [...s.dismissed, s.callId] : s.dismissed };
    case "call.started":
      if (s.dismissed.includes(ev.data.call_id)) return { ...initialCallState, dismissed: s.dismissed, ignoring: true }; // a replay of a call already dismissed
      // Same call id again = an SSE reconnect replaying history: keep the timer running.
      return {
        ...initialCallState, dismissed: s.dismissed, started: true, callId: ev.data.call_id, leadName: ev.data.lead_name, mode: ev.data.mode ?? null,
        startedAtMs: s.callId === ev.data.call_id && s.startedAtMs ? s.startedAtMs : Date.now(),
      };
    case "stage":
      return { ...s, stages: { ...s.stages, [ev.data.stage]: ev.data.status } };
    case "partial":
      return { ...s, partial: ev.data.text };
    case "turn": {
      const turns = s.turns.slice();
      turns[ev.data.index] = ev.data; // same index replaces (interrupted / latency updates)
      return { ...s, turns, partial: ev.data.speaker === "customer" ? "" : s.partial };
    }
    case "fields":
      return { ...s, fields: ev.data.fields, flags: ev.data.flags };
    case "sentiment":
      return { ...s, sentiment: ev.data.sentiment };
    case "latency":
      return { ...s, latencies: { ...s.latencies, [ev.data.turn_index]: ev.data.ms } };
    case "outcome":
      return { ...s, outcome: ev.data };
    case "handover":
      return { ...s, handover: true };
    case "call.ended":
      return { ...s, ended: true, partial: "", endedAtMs: s.endedAtMs ?? Date.now() };
    case "learning":
    case "human_call":
      return s; // about the library / an uploaded call, not the call on screen
    case "error":
      // The history replay on SSE reconnect re-sends events; never list the same message twice in a row.
      return s.errors[s.errors.length - 1] === ev.data.message ? s : { ...s, errors: [...s.errors, ev.data.message] };
  }
}

// Latency for a turn: the turn's own value, else a separate `latency` event.
export function latencyOf(s: CallState, t: Turn): number | null {
  return t.latency_ms ?? s.latencies[t.index] ?? null;
}

export function latencyStats(s: CallState): { avg: number; max: number } | null {
  const ms = s.turns.filter(Boolean).map((t) => latencyOf(s, t)).filter((v): v is number => v != null);
  if (ms.length === 0) return null;
  return { avg: Math.round(ms.reduce((a, b) => a + b, 0) / ms.length), max: Math.max(...ms) };
}

export function outcomeFromSaved(c: SavedCall): Outcome {
  return { outcome: c.outcome, sub_outcome: c.sub_outcome, lead_score: c.lead_score, summary: c.summary, cost_inr: c.cost_inr };
}

export function callSeconds(s: CallState, nowMs: number): number {
  if (s.startedAtMs === null) return 0;
  return Math.max(0, Math.round(((s.endedAtMs ?? nowMs) - s.startedAtMs) / 1000));
}

// The stage the call is on = the last stage that was published as pending. Optional stages are never
// "current": nothing is asked about them on its own.
export function currentStage(
  stages: Record<string, StageStatus>,
  order: readonly string[] = DEFAULT_STAGES,
  optional: readonly string[] = [],
): string | null {
  const pending = order.filter((st) => !optional.includes(st) && stages[st] === "pending");
  return pending.length ? pending[pending.length - 1] : null;
}

export type StepRow = { stage: string; status: StageStatus; optional: boolean };

// Stepper rows: the stages the call has reached plus the next REQUIRED one. Optional stages inside that
// range show muted (captured = passed, else skipped, whatever the server published, so they are never
// pending or failed); an optional stage beyond it appears only once something was captured for it.
export function reachedStages(
  stages: Record<string, StageStatus>,
  order: readonly string[] = DEFAULT_STAGES,
  optional: readonly string[] = [],
  captured: (stage: string) => boolean = () => false,
): StepRow[] {
  const required = order.filter((st) => !optional.includes(st));
  const lastReq = required.reduce((acc, st, i) => (stages[st] ? i : acc), -1);
  const next = required[lastReq + 1];
  const bound = next !== undefined ? order.indexOf(next) : order.length - 1;
  const rows: StepRow[] = [];
  order.forEach((stage, i) => {
    const isOptional = optional.includes(stage);
    if (i > bound && !(isOptional && captured(stage))) return;
    rows.push({
      stage,
      optional: isOptional,
      status: isOptional ? (captured(stage) ? "passed" : "skipped") : (stages[stage] ?? "pending"),
    });
  });
  return rows;
}

// AI-written bot turns and script fallbacks. Counted live from the turns; once the call has ended the
// server's own totals win if it sent them.
export function aiTurnCounts(s: CallState): { generated: number; fallback: number } {
  const turns = s.turns.filter((t) => t && t.speaker === "bot");
  const live = { generated: turns.filter((t) => t.generated).length, fallback: turns.filter((t) => t.fallback).length };
  const o = s.outcome;
  return s.ended && o && o.generated_turns !== undefined
    ? { generated: o.generated_turns, fallback: o.fallback_turns ?? live.fallback }
    : live;
}

// How many new suggestions a `learning` event announces: the server sends a count, but accept a list too.
export function learningCount(d: { call_id?: string; lead_name?: string; suggestions?: number | unknown[] }): number {
  const n = Array.isArray(d.suggestions) ? d.suggestions.length : d.suggestions;
  return typeof n === "number" && Number.isFinite(n) && n > 0 ? Math.floor(n) : 0;
}
