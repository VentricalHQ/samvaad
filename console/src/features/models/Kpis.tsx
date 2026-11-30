import { ArrowDown, ArrowUp } from "lucide-react";
import { cn } from "@/lib/cn";
import type { MetricChange, ModelSummary } from "@/lib/models";
import { DASH, benchLabel, deltaText, deltaTone, languageSummary, msText, numText, pctText } from "./model";

function Tile({ label, value, foot, delta, small }: { label: string; value: string; foot?: string; delta?: number | null; small?: boolean }) {
  const up = delta != null && delta > 0.0005, down = delta != null && delta < -0.0005;
  const Icon = up ? ArrowUp : down ? ArrowDown : null;
  return (
    <div className="min-w-0 rounded-card border border-border bg-surface px-5 py-4 shadow-e-sm">
      <p className="text-[11px] font-semibold uppercase tracking-[0.08em] text-subtle">{label}</p>
      <p className={cn("tabular mt-1.5 font-semibold leading-tight", small ? "py-0.5 text-lg leading-snug" : "text-3xl")} title={small ? value : undefined}>{value}</p>
      <p className="tabular mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-muted">
        {foot && <span>{foot}</span>}
        {Icon && <span className={cn("inline-flex shrink-0 items-center gap-0.5 font-medium", deltaTone(delta) === "success" ? "text-success-fg" : "text-danger-fg")}><Icon className="h-3 w-3" aria-hidden />{deltaText(delta)}</span>}
      </p>
    </div>
  );
}

// The numbers that matter at a glance: one tile per benchmark (accuracy, with macro-F1 and the change since the last version),
// latency, languages and data. `metrics` is the changelog's score changes, matched by benchmark name.
export function Kpis({ model, metrics }: { model: ModelSummary; metrics?: Record<string, MetricChange> | null }) {
  const ORDER = ["real_bot_calls", "corpus_test", "gold"]; // the real calls first, then the corpus test, then the gold set
  const benches = Object.entries(model.benchmarks ?? {}).sort((a, b) => (ORDER.indexOf(a[0]) + 1 || 99) - (ORDER.indexOf(b[0]) + 1 || 99));
  const langs = languageSummary(model.languages);
  return (
    <div className="grid grid-cols-1 gap-4 min-[520px]:grid-cols-2 xl:grid-cols-3" aria-label="Key numbers">
      {benches.map(([name, b]) => (
        <Tile key={name} label={benchLabel(name)} value={pctText(b?.accuracy)} foot={`${b?.n != null ? `${numText(b.n)} turns · ` : ""}macro-F1 ${pctText(b?.macro_f1)}`} delta={metrics?.[name]?.delta} />
      ))}
      {benches.length === 0 && <Tile label="Benchmarks" value={DASH} foot="none recorded" />}
      {benches.length > 0 && !benches.some(([k]) => k === "gold") && <Tile label="Gold set" value={DASH} foot="after the gold check" />}
      <Tile label="Latency" value={msText(model.latency?.p50_ms)} foot={`p95 ${msText(model.latency?.p95_ms)}`} />
      <Tile label="Languages" small value={langs?.main ?? DASH} foot={langs ? langs.sub || "no others partly supported" : "not recorded"} />
      <Tile label="Training data" value={numText(model.data?.total_rows)} foot={model.classes != null ? `${model.classes} classes` : "rows"} />
    </div>
  );
}
