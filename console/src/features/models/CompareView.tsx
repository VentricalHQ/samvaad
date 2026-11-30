import { useEffect, useState } from "react";
import { StatusPill } from "@/design-system";
import { modelLabel } from "@/lib/family";
import type { Compare, ModelsApi, ModelSummary } from "@/lib/models";
import { DASH, benchLabel, classChanges, deltaText, deltaTone, msText, numText, pctText, sourceItems } from "./model";

const Delta = ({ d }: { d: number | null | undefined }) => <StatusPill tone={deltaTone(d)} className="normal-case tabular">{deltaText(d)}</StatusPill>;

// Two versions side by side: score changes on the benchmarks they share, per-class F1 changes, the data diff and latency.
export function CompareView({ api, a, b, family, models, onPick, lead, bare }: { api: ModelsApi; a: string; b: string; family?: string; models: ModelSummary[]; onPick: (a: string, b: string) => void; lead?: React.ReactNode; bare?: boolean }) {
  const [data, setData] = useState<Compare | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    setData(null); setErr(null);
    if (a === b) return;
    let ok = true;
    api.compare(a, b, family).then((c) => ok && setData(c), (e: Error) => ok && setErr(e.message));
    return () => { ok = false; };
  }, [api, a, b, family]);

  const opts = models.map((m) => <option key={m.version} value={m.version}>{modelLabel(m.family, m.version, m.display_name)}{m.is_current ? " (current)" : ""}{m.kind === "experiment" ? " · experiment" : ""}</option>);
  const sel = "tabular h-8 rounded-input border border-border bg-surface px-2 text-sm";
  return (
    <section aria-label="Compare versions" className={bare ? "" : "rounded-card border border-border bg-surface p-4"}>
      <div className="flex flex-wrap items-center gap-2 text-sm">
        {lead}
        {!bare && <h3 className="mr-2 font-semibold">Compare</h3>}
        <label className="sr-only" htmlFor="cmp-a">From</label><select id="cmp-a" value={a} onChange={(e) => onPick(e.target.value, b)} className={sel}>{opts}</select>
        <span className="text-muted">→</span>
        <label className="sr-only" htmlFor="cmp-b">To</label><select id="cmp-b" value={b} onChange={(e) => onPick(a, e.target.value)} className={sel}>{opts}</select>
      </div>
      {a === b && <p className="mt-3 text-sm text-muted">Pick two different versions.</p>}
      {err && <p role="alert" className="mt-3 text-sm text-danger-fg">{err}</p>}
      {a !== b && !data && !err && <p className="mt-3 text-sm text-muted">Loading…</p>}
      {data && <Body c={data} />}
    </section>
  );
}

function Body({ c }: { c: Compare }) {
  const benches = Object.entries(c.benchmarks);
  const lat = c.latency;
  return (
    <div className="mt-4 space-y-5">
      <div>
        <h4 className="mb-1.5 text-xs font-medium uppercase tracking-wide text-subtle">Benchmarks</h4>
        {benches.length === 0 && <p className="text-sm text-muted">Neither version has benchmark results.</p>}
        <div className="space-y-3">
          {benches.map(([name, x]) => (
            <div key={name} className="rounded-input border border-border p-3">
              <div className="flex flex-wrap items-center gap-2"><span className="text-sm font-medium">{benchLabel(name)}</span>{x.n && <span className="tabular text-xs text-subtle">n={numText(x.n[0])} → {numText(x.n[1])}</span>}</div>
              {!x.comparable ? (
                <p className="mt-1 text-sm text-warning-fg">Not comparable: {x.reason ?? "the benchmark set changed"}.{x.a && x.b ? " Both scores are shown, but not the change." : ""}</p>
              ) : null}
              {x.a && x.b && (
                <dl className="mt-2 grid gap-x-6 gap-y-1 text-sm sm:grid-cols-2">
                  <div className="flex flex-wrap items-center gap-2"><dt className="w-20 text-xs text-muted">Accuracy</dt><dd className="tabular">{pctText(x.a.accuracy)} → {pctText(x.b.accuracy)}</dd>{x.comparable && <Delta d={x.delta?.accuracy} />}</div>
                  <div className="flex flex-wrap items-center gap-2"><dt className="w-20 text-xs text-muted">Macro-F1</dt><dd className="tabular">{pctText(x.a.macro_f1)} → {pctText(x.b.macro_f1)}</dd>{x.comparable && <Delta d={x.delta?.macro_f1} />}</div>
                </dl>
              )}
              {x.comparable && x.per_class_f1_delta && (
                <details className="mt-2"><summary className="cursor-pointer text-xs font-medium text-accent">F1 change per class</summary>
                  <ul className="mt-1.5 grid gap-x-6 gap-y-1 sm:grid-cols-2">
                    {classChanges(x.per_class_f1_delta).map(([cls, d]) => <li key={cls} className="flex items-center justify-between gap-2 text-sm"><span>{cls}</span><Delta d={d} /></li>)}
                  </ul>
                </details>
              )}
            </div>
          ))}
        </div>
      </div>

      <div>
        <h4 className="mb-1.5 text-xs font-medium uppercase tracking-wide text-subtle">Training data</h4>
        <p className="text-sm"><span className="tabular">{numText(c.a.data?.total_rows)}</span> → <span className="tabular">{numText(c.b.data?.total_rows)}</span> rows</p>
        {c.data_diff ? Object.entries(c.data_diff).map(([k, v]) => (
          <dl key={k} className="mt-1 space-y-0.5 text-sm">
            {(["added", "removed", "kept"] as const).map((w) => { const items = sourceItems(v[w]); return items.length || w !== "kept" ? <div key={w} className="flex gap-2"><dt className="w-16 shrink-0 text-xs text-muted">{w[0].toUpperCase() + w.slice(1)}</dt><dd className="min-w-0 break-words">{items.length ? items.join(", ") : <span className="text-subtle">{typeof v[w] === "number" ? numText(v[w] as number) : DASH}</span>}</dd></div> : null; })}
          </dl>
        )) : <p className="mt-1 text-sm text-muted">{c.data_diff_note ?? "No data diff available."}</p>}
      </div>

      {lat && (
        <div>
          <h4 className="mb-1.5 text-xs font-medium uppercase tracking-wide text-subtle">Latency</h4>
          <p className="tabular text-sm">p50 {msText(lat.a?.p50_ms)} → {msText(lat.b?.p50_ms)} · p95 {msText(lat.a?.p95_ms)} → {msText(lat.b?.p95_ms)}</p>
        </div>
      )}
    </div>
  );
}
