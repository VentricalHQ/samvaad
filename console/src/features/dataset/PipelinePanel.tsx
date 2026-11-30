import { useCallback, useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import { StatusPill } from "@/design-system";
import { cn } from "@/lib/cn";
import { type DatasetApi, type Pipeline, STAGES } from "@/lib/dataset";
import { countText, etaText, nice, pctOf } from "./model";

export const REFRESH_MS = 5000;

// The run that is turning calls into labelled data: how far it is, how many are in each stage, how fast, and when it should finish.
// While a run is active it refreshes by itself every 5 seconds; when there is none it stays quiet and does not poll.
export function PipelinePanel({ api }: { api: DatasetApi }) {
  const [p, setP] = useState<Pipeline | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = useCallback(() => api.pipeline().then((x) => { setP(x); setErr(null); }, (e: Error) => setErr(e.message)), [api]);
  useEffect(() => { void load(); }, [load]);
  const active = !!p?.active;
  useEffect(() => {
    if (!active) return;
    const t = setInterval(() => void load(), REFRESH_MS);
    return () => clearInterval(t);
  }, [active, load]);

  if (err && !p) return <p role="alert" className="rounded-card border border-border bg-surface p-3 text-sm text-muted">The pipeline status is not available: {err}</p>;
  if (!p) return <div className="h-24 animate-pulse rounded-card border border-border bg-surface" aria-busy="true" aria-label="Loading the pipeline" />;
  const left = Math.max(0, p.total - p.done - p.failed);
  const w = (n: number) => `${p.total ? (n / p.total) * 100 : 0}%`;
  return (
    <section aria-label="Pipeline" className={cn("rounded-card border bg-surface p-4", active ? "border-accent/40 shadow-sm" : "border-border")}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <h3 className="text-sm font-semibold">Pipeline</h3>
        {p.run && <span className="tabular text-xs text-subtle" title="The current run">{p.run}</span>}
        {p.batch != null && <span className="tabular text-sm">Batch <span className="font-semibold">{p.batch}</span>{p.batch_total != null ? ` of ${p.batch_total}` : ""}</span>}
        {active ? <StatusPill tone="info" className="normal-case"><Loader2 className="h-3 w-3 animate-spin" aria-hidden />Running</StatusPill> : <StatusPill tone="neutral" className="normal-case">{p.total ? "Finished" : "No run"}</StatusPill>}
        {p.total > 0 && <span className="tabular text-sm"><span className="font-semibold">{countText(p.done)}</span>/{countText(p.total)} done{p.failed > 0 && <span className="text-danger-fg"> · {countText(p.failed)} failed</span>}</span>}
        {active && <span className="tabular ml-auto text-xs text-muted">{p.rate_per_min != null ? `${Math.round(p.rate_per_min)} per minute` : "rate unknown"} · about {etaText(p.eta_s)} left</span>}
      </div>
      {p.total > 0 && (
        <>
          <div className="mt-3 flex h-2.5 gap-0.5 overflow-hidden rounded-[4px] bg-surface-2" role="progressbar" aria-valuemin={0} aria-valuemax={p.total} aria-valuenow={p.done} aria-label={`${pctOf(p.done, p.total)} done`}>
            <span className="h-full bg-success-fg" style={{ width: w(p.done) }} title={`Done: ${p.done}`} />
            {p.failed > 0 && <span className="h-full bg-danger-fg" style={{ width: w(p.failed) }} title={`Failed: ${p.failed}`} />}
            <span className="sr-only">{left} left</span>
          </div>
          <ul className="mt-3 flex flex-wrap gap-x-5 gap-y-1.5" aria-label="Calls per stage">
            {STAGES.map((s) => (
              <li key={s} className={cn("text-sm", (p.stages[s] ?? 0) === 0 && "text-subtle")}><span className="text-xs text-muted">{nice(s)}</span> <span className="tabular font-semibold">{countText(p.stages[s] ?? 0)}</span></li>
            ))}
          </ul>
          {p.transcribed != null && <p className="tabular mt-2 text-sm text-muted">Transcribed <span className="font-semibold text-text">{countText(p.transcribed)}</span>{p.labelling_pending != null && <> · waiting for labels <span className="font-semibold text-text">{countText(p.labelling_pending)}</span></>}</p>}
          {p.batches.length > 0 && (
            <div className="mt-4 overflow-x-auto rounded-input border border-border">
              <table className="w-full min-w-[34rem] text-sm">
                <thead><tr className="border-b border-border bg-surface-2 text-left text-xs text-subtle"><th className="px-3 py-1.5 font-medium">Batch</th><th className="px-3 py-1.5 font-medium">Status</th><th className="px-3 py-1.5 text-right font-medium">Transcribed</th><th className="px-3 py-1.5 text-right font-medium">Labelled</th><th className="px-3 py-1.5 text-right font-medium">Failed</th><th className="px-3 py-1.5 text-right font-medium">Time left</th></tr></thead>
                <tbody>{p.batches.map((b) => (
                  <tr key={b.batch} className="border-b border-border last:border-0">
                    <td className="tabular px-3 py-1.5 font-medium">{b.batch}</td>
                    <td className="px-3 py-1.5"><StatusPill tone={b.status === "done" ? "success" : b.status === "queued" ? "neutral" : "info"} className="normal-case">{b.status ? nice(b.status) : "–"}</StatusPill></td>
                    <td className="tabular px-3 py-1.5 text-right">{countText(b.transcribed)}{b.total != null ? <span className="text-subtle"> / {countText(b.total)}</span> : null}</td>
                    <td className="tabular px-3 py-1.5 text-right">{countText(b.labelled)}{b.total != null ? <span className="text-subtle"> / {countText(b.total)}</span> : null}</td>
                    <td className={cn("tabular px-3 py-1.5 text-right", (b.failed ?? 0) > 0 && "text-danger-fg")}>{countText(b.failed)}</td>
                    <td className="tabular px-3 py-1.5 text-right text-muted">{b.status === "done" || b.eta_s === 0 ? "none left" : etaText(b.eta_s)}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          )}
          {active && <p className="mt-2 text-xs text-subtle">Updates every {REFRESH_MS / 1000} seconds while the run is going.{err && <span className="text-warning-fg"> The last update failed: {err}</span>}</p>}
        </>
      )}
    </section>
  );
}
