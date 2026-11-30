import { ApiError, req } from "./api";

// Track B's human-likeness scorecard: GET /api/calls/{id}/scorecard and GET /api/scorecards. Any metric can be null (no data).
export type Range = [number, number];
export type Targets = { bot_words_per_turn: Range | number; first_audio_ms: Range; ack_rate: number; ji_rate: number; questions_per_min: number };
export type FirstAudio = { n: number; p50: number | null; p95: number | null };
export type Metrics = {
  bot_words_per_turn: number | null;
  first_audio_ms: FirstAudio | null;
  ack_rate: number | null;
  ji_rate: number | null;
  repeated_asks: number | null;
  identical_replies: number | null;
  barge_ins: number | null;
  questions_per_min: number | null;
  samvad_share: number | null;
  customer_repeat_complaint: number | null;
  question_order?: { asked: string[]; score: number | null } | null; // one call
  question_order_score?: number | null; // a group of calls
};
export type BenchRow = { calls: number; agent_turns: number; bot_words_per_turn: number | null; ack_rate: number | null; ji_rate: number | null; questions_per_min: number | null };
export type Benchmark = { generated_at: string; Hot: BenchRow; Cold: BenchRow; Moderate: BenchRow; Unclassified: BenchRow };

export type CallScorecard = {
  call_id: string;
  script_version: string | null;
  samvad_led: boolean;
  outcome: string | null;
  sub_outcome: string | null;
  duration_s: number | null;
  turns: { bot_replies: number; customer: number };
  metrics: Metrics;
  targets: Targets;
  definitions: Record<string, string>;
  benchmark: Benchmark | null;
};
export type ScorecardGroup = { script_version: string | null; samvad_led: boolean; calls: number; metrics: Metrics; outcomes: Record<string, number> };
export type ScorecardGroups = { groups: ScorecardGroup[]; targets: Targets; definitions: Record<string, string>; benchmark: Benchmark | null };

// The five metrics that have a target (and a human benchmark), in the order they are shown.
export type TargetKey = keyof Targets;
export const TARGET_KEYS: TargetKey[] = ["bot_words_per_turn", "first_audio_ms", "ack_rate", "ji_rate", "questions_per_min"];
export const LABEL: Record<TargetKey, string> = {
  bot_words_per_turn: "Words per bot turn",
  first_audio_ms: "First audio (median)",
  ack_rate: "Acknowledgement rate",
  ji_rate: "जी rate",
  questions_per_min: "Questions per minute",
};

// What to compare against: human agents' figures (hot calls, counted the same way) when the benchmark is loaded, the blueprint
// targets otherwise. First audio has no human figure, so it always uses the blueprint's. A figure the benchmark lacks falls back too.
export function goalsFrom(blueprint: Targets, b: Benchmark | null): { targets: Targets; human: boolean; calls: number } {
  if (!b) return { targets: blueprint, human: false, calls: 0 };
  const h = b.Hot;
  const targets: Targets = {
    ...blueprint,
    bot_words_per_turn: h.bot_words_per_turn ?? blueprint.bot_words_per_turn,
    ack_rate: h.ack_rate ?? blueprint.ack_rate,
    ji_rate: h.ji_rate ?? blueprint.ji_rate,
    questions_per_min: h.questions_per_min ?? blueprint.questions_per_min,
  };
  return { targets, human: true, calls: b.Hot.calls + b.Cold.calls + b.Moderate.calls + b.Unclassified.calls };
}
export const sourceText = (g: { human: boolean; calls: number }) => (g.human ? `vs human agents (${g.calls.toLocaleString("en-IN")} calls)` : "vs the blueprint targets");

// A metric as one number: first audio is its median.
export function valueOf(m: Metrics, k: TargetKey): number | null {
  return k === "first_audio_ms" ? (m.first_audio_ms?.p50 ?? null) : m[k];
}

export const fmt = (k: TargetKey, v: number | null): string => {
  if (v == null) return "–";
  if (k === "first_audio_ms") return `${Math.round(v)} ms`;
  if (k === "ack_rate" || k === "ji_rate") return `${Math.round(v * 100)}%`;
  return v.toFixed(1);
};
export const fmtTarget = (k: TargetKey, t: Targets): string => {
  const x = t[k];
  return Array.isArray(x) ? (k === "first_audio_ms" ? `${x[0]}–${x[1]} ms` : `${x[0]}–${x[1]}`) : fmt(k, x);
};

// Point targets have no band of their own, so "within" means within 20% of the target.
export const POINT_TOLERANCE = 0.2;

// Words per turn (blueprint): inside the range. First audio: no slower than the top of the range (faster is fine). The rest: within 20% of the target.
export function check(k: TargetKey, v: number | null, t: Targets): "within" | "outside" | null {
  if (v == null) return null;
  const x = t[k];
  if (!Array.isArray(x)) return Math.abs(v - x) <= x * POINT_TOLERANCE ? "within" : "outside";
  if (k === "first_audio_ms") return v <= x[1] ? "within" : "outside";
  return v >= x[0] && v <= x[1] ? "within" : "outside";
}

export const scorecardApi = {
  // null: the call is unknown to the server (404).
  call: async (id: string): Promise<CallScorecard | null> => {
    try {
      return await req<CallScorecard>(`/calls/${encodeURIComponent(id)}/scorecard`);
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) return null;
      throw e;
    }
  },
  groups: (opts: { script?: string; samvad_led?: boolean } = {}) => {
    const q = new URLSearchParams();
    if (opts.script) q.set("script", opts.script);
    if (opts.samvad_led !== undefined) q.set("samvad_led", String(opts.samvad_led));
    const s = q.toString();
    return req<ScorecardGroups>(`/scorecards${s ? `?${s}` : ""}`);
  },
};
