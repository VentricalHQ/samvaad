// The Dataset page's data: Track D's /api/dataset. Every part can be missing: the page shows a dash. The shapes are the agreed ones and
// are read in one place (the normalisers below), so a change in the server's names is a change here only.
export type Quality = "good" | "average" | "bad";
export type QualityBucket = Quality | "unrated";
export type DatasetSummary = {
  calls: number; training_calls: number | null; turns: number; labelled_pct: number | null; // 0-1
  labelled_turns: number | null; labelled_total: number | null; // both sides, inside the training calls
  by_quality: Partial<Record<QualityBucket, number>>; by_label_kind: Record<string, number>; by_kind: Record<string, number>; by_source: Record<string, number>; languages: Record<string, number>;
  labels: { customer_intent: Record<string, number>; agent_act: Record<string, number> };
};
export type DatasetCall = { id: string; source: string | null; kind: string | null; quality: Quality | null; labelled: boolean; labelled_turns: number | null; turns: number | null; duration_s: number | null; language: string | null; agent_tier: string | null; at: string | null };
export type DatasetCallList = { total: number; calls: DatasetCall[] };
// A turn has any number of labels: its kind (agent act, answer, objection, question, intent, other), the label, who gave it, and whether it worked.
export type TurnLabel = { kind: string; label: string; source: string | null; worked: boolean | null };
export type DatasetTurn = { index: number; speaker: "agent" | "customer" | "other"; text: string; labels: TurnLabel[] };
export type DatasetCallDetail = DatasetCall & { turn_list: DatasetTurn[] };
export type Stage = "queued" | "downloading" | "transcribing" | "labelling" | "done";
export const STAGES: Stage[] = ["queued", "downloading", "transcribing", "labelling", "done"];
// One batch of the run (Track D: batches 1 to 5). `transcribed` is calls whose masked transcript is stored (waiting for labels, or done);
// `labelled` is calls fully done. eta_s is the transcription time left for the batch: 0 when none, null while the rate is unknown.
export type Batch = {
  batch: string; total: number | null; queued: number | null; transcribing: number | null; transcribed: number | null; labelled: number | null;
  failed: number | null; status: "queued" | "transcribing" | "labelling" | "done" | string | null; eta_s: number | null;
};
export type Pipeline = {
  active: boolean; total: number; done: number; failed: number; stages: Partial<Record<Stage, number>>; rate_per_min: number | null; eta_s: number | null;
  run: string | null; batch: number | null; batch_total: number | null; batches: Batch[];
  transcribed: number | null; labelling_pending: number | null; // totals across all batches
};
export type CallFilters = { source?: string; kind?: string; language?: string; quality?: string; labelled?: "yes" | "no" };

export type DatasetApi = {
  isMock: boolean;
  summary: () => Promise<DatasetSummary>;
  calls: (f: CallFilters, offset: number, limit: number) => Promise<DatasetCallList>;
  call: (id: string) => Promise<DatasetCallDetail>;
  pipeline: () => Promise<Pipeline>;
};

const num = (v: unknown): number => (typeof v === "number" && Number.isFinite(v) ? v : 0);
const numOrNull = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const str = (v: unknown): string | null => (typeof v === "string" && v ? v : null);
const counts = (v: unknown): Record<string, number> => (v && typeof v === "object" ? Object.fromEntries(Object.entries(v as Record<string, unknown>).map(([k, n]) => [k, num(n)])) : {});
const rec = (v: unknown): Record<string, unknown> => (v && typeof v === "object" ? (v as Record<string, unknown>) : {});
const quality = (v: unknown): Quality | null => (v === "good" || v === "average" || v === "bad" ? v : null);

export function normaliseSummary(raw: unknown): DatasetSummary {
  const r = rec(raw), l = rec(r.labels), lab = rec(r.labelled);
  const side = (k: string) => { const x = rec(lab[k]); return { labelled: num(x.labelled), total: num(x.total) }; };
  const c = side("customer"), a = side("agent");
  const pct = numOrNull(r.labelled_pct);
  const total = c.total + a.total;
  return {
    calls: num(r.calls), training_calls: numOrNull(r.training_calls), turns: num(r.turns), labelled_pct: pct == null ? null : pct > 1 ? pct / 100 : pct, // a server may send 62 or 0.62
    labelled_turns: total > 0 ? c.labelled + a.labelled : null, labelled_total: total > 0 ? total : null,
    by_quality: counts(r.by_quality), by_label_kind: counts(r.by_label_kind), by_kind: counts(r.by_kind), by_source: counts(r.by_source), languages: counts(r.languages),
    labels: { customer_intent: counts(l.customer_intent), agent_act: counts(l.agent_act) },
  };
}
// The list and the detail name things differently (call_id/id, call_kind/kind): both are read.
export const normaliseCall = (raw: unknown): DatasetCall => {
  const r = rec(raw);
  const labelled = numOrNull(r.labelled_turns);
  return {
    id: str(r.call_id) ?? str(r.id) ?? "?", source: str(r.source), kind: str(r.call_kind) ?? str(r.kind), quality: quality(r.quality),
    labelled: r.labelled === true || (labelled != null && labelled > 0), labelled_turns: labelled, turns: numOrNull(r.turns), duration_s: numOrNull(r.duration_s),
    language: str(r.language), agent_tier: str(r.agent_tier), at: str(r.at),
  };
};
export function normaliseDetail(raw: unknown): DatasetCallDetail {
  const r = rec(raw);
  const turns = Array.isArray(r.turns) ? r.turns : [];
  const call = normaliseCall({ ...rec(r.call ?? r), turns: turns.length });
  const labelled = turns.filter((t) => Array.isArray(rec(t).labels) && (rec(t).labels as unknown[]).length > 0).length;
  return {
    ...call, labelled: call.labelled || labelled > 0, labelled_turns: call.labelled_turns ?? labelled,
    turn_list: turns.map((t, i) => {
      const x = rec(t), role = x.role ?? x.speaker;
      return {
        index: num(x.idx ?? x.index ?? i), speaker: role === "agent" || role === "customer" ? role : "other", text: str(x.text) ?? "",
        labels: (Array.isArray(x.labels) ? x.labels : []).map((y) => { const z = rec(y); return { kind: str(z.kind) ?? "other", label: str(z.label) ?? "?", source: str(z.source), worked: typeof z.worked === "boolean" ? z.worked : null }; }),
      };
    }),
  };
}
export function normalisePipeline(raw: unknown): Pipeline {
  const r = rec(raw);
  // "active" is how many calls are being worked on right now (a count), or a plain flag.
  const active = typeof r.active === "number" ? r.active > 0 : r.active === true;
  const eta = numOrNull(r.eta_s) ?? (numOrNull(r.eta_minutes) != null ? numOrNull(r.eta_minutes)! * 60 : null);
  // The batches are a list; the current batch is the lowest one not done, and the total is how many there are (the server sends neither).
  const list = Array.isArray(r.batches) ? r.batches : Array.isArray(r.by_batch) ? r.by_batch : [];
  const batches: Batch[] = list.map((b, i) => {
    const x = rec(b);
    const mins = numOrNull(x.eta_minutes);
    return {
      batch: str(x.batch) ?? str(x.id) ?? String(numOrNull(x.batch) ?? numOrNull(x.id) ?? i + 1), total: numOrNull(x.total), queued: numOrNull(x.queued), transcribing: numOrNull(x.transcribing),
      transcribed: numOrNull(x.transcribed), labelled: numOrNull(x.labelled) ?? numOrNull(x.done), failed: numOrNull(x.failed), status: str(x.status) ?? str(x.stage), eta_s: numOrNull(x.eta_s) ?? (mins != null ? mins * 60 : null),
    };
  });
  const open = batches.filter((b) => b.status !== "done").map((b) => Number(b.batch)).filter((n) => Number.isFinite(n));
  return {
    active, total: num(r.total), done: num(r.done), failed: num(r.failed), stages: counts(r.stages ?? r.by_stage) as Pipeline["stages"], rate_per_min: numOrNull(r.rate_per_min), eta_s: eta,
    run: str(r.current_run) ?? str(r.run), batch: numOrNull(r.batch) ?? numOrNull(r.current_batch) ?? (open.length ? Math.min(...open) : null), batch_total: numOrNull(r.batch_total) ?? (batches.length || null), batches,
    transcribed: numOrNull(r.transcribed), labelling_pending: numOrNull(r.labelling_pending),
  };
}
