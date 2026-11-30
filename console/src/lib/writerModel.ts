// The reply-writer's own record (GET /api/models/{bundle}, components[i].model.record). It has no benchmarks, per-class results
// or contract like intent and chooser, so it gets its own small view. Every field can be missing.
const obj = (v: unknown): Record<string, unknown> => (v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : {});
const num = (v: unknown) => (typeof v === "number" && Number.isFinite(v) ? v : null);
const str = (v: unknown) => (typeof v === "string" && v.trim() ? v : null);

export type WriterEval = { n: number; passAll: number | null; harsh: string | null; other: string | null; sarvamHarsh: string | null; sarvamOther: string | null };
export type WriterView = {
  baseModel: string | null;
  adapter: string | null;
  hosted: boolean | null;
  trainRows: number | null;
  validRows: number | null;
  eval60: WriterEval | null;
  latency: { fullP50: number | null; fullP95: number | null; streamedP50: number | null; streamedP95: number | null; note: string | null } | null;
  note: string | null;
};

const outOf = (a: unknown, b: unknown) => (num(a) != null && num(b) != null ? `${num(a)} of ${num(b)}` : null);

export function writerView(record: unknown): WriterView {
  const r = obj(record), ad = obj(r.adapter), data = obj(r.data), ev = obj(obj(r.evaluation).eval60), lat = obj(r.latency), life = obj(r.lifecycle);
  const n = num(ev.n);
  const hasLat = ["full_p50_ms", "full_p95_ms", "streamed_p50_ms", "streamed_p95_ms"].some((k) => num(lat[k]) != null);
  return {
    baseModel: str(r.base_model),
    adapter: str(ad.name),
    hosted: typeof ad.hosted === "boolean" ? ad.hosted : null,
    trainRows: num(data.train_rows),
    validRows: num(data.valid_rows),
    eval60: n == null ? null : { n, passAll: num(ev.pass_all), harsh: outOf(ev.pass_harsh, ev.of_harsh), other: outOf(ev.pass_other, ev.of_other), sarvamHarsh: outOf(ev.sarvam_harsh, ev.of_harsh), sarvamOther: outOf(ev.sarvam_other, ev.of_other) },
    latency: hasLat ? { fullP50: num(lat.full_p50_ms), fullP95: num(lat.full_p95_ms), streamedP50: num(lat.streamed_p50_ms), streamedP95: num(lat.streamed_p95_ms), note: str(lat.note) } : null,
    note: str(life.note),
  };
}

// The listener's (Samvaad Suno) record: base model, tuning, runtime, audio and decode settings. Also no benchmarks. Every field can be missing.
export type SunoView = { baseModel: string | null; tuning: string | null; runtime: string | null; audio: string | null; endpointing: string | null; status: string | null; note: string | null; versusSarvam: string | null };
const scalar = (v: unknown) => (typeof v === "string" && v.trim() ? v : typeof v === "number" || typeof v === "boolean" ? String(v) : null);
const brief = (v: unknown): string | null => {
  if (typeof v === "object" && v !== null && !Array.isArray(v)) { const s = Object.entries(v).map(([k, x]) => (scalar(x) ? `${k.replace(/_/g, " ")} ${scalar(x)}` : null)).filter(Boolean).join(", "); return s || null; }
  return scalar(v);
};
export function sunoView(record: unknown): SunoView {
  const r = obj(record), audio = obj(r.audio), life = obj(r.lifecycle), ev = obj(r.evaluation);
  const a = [scalar(audio.encoding), num(audio.rate) != null ? `${num(audio.rate)} Hz` : null, scalar(audio.language)].filter(Boolean).join(" · ");
  return { baseModel: scalar(r.base_model), tuning: brief(r.tuning), runtime: brief(r.runtime), audio: a || null, endpointing: brief(audio.endpointing), status: str(life.status), note: str(life.note), versusSarvam: brief(ev.vs_sarvam) };
}
