import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { PageHeader } from "@/components/PageHeader";
import { ErrorState, Skeleton } from "@/design-system";
import { cn } from "@/lib/cn";
import type { CallFilters, DatasetSummary } from "@/lib/dataset";
import { getDatasetApi } from "@/lib/datasetApi";
import { BarList, QualityBar } from "./Charts";
import { CallsView } from "./CallsView";
import { PipelinePanel } from "./PipelinePanel";
import { countText, labelName, langName, pctOf } from "./model";

function Tile({ label, value, foot, bar }: { label: string; value: string; foot?: string; bar?: number | null }) {
  return (
    <div className="min-w-0 rounded-card border border-border bg-surface px-3 py-2.5">
      <p className="truncate text-xs text-muted">{label}</p>
      <p className="tabular mt-0.5 text-xl font-semibold leading-tight">{value}</p>
      {bar != null && <div className="mt-1.5 h-1.5 overflow-hidden rounded-r-[4px] bg-surface-2"><div className="h-full rounded-r-[4px] bg-accent" style={{ width: `${Math.round(bar * 100)}%` }} /></div>}
      {foot && <p className="tabular mt-1 truncate text-xs text-subtle" title={foot}>{foot}</p>}
    </div>
  );
}

// The dataset the models learn from: what is in it (calls, turns, how much is labelled, quality, kinds, languages, label distributions),
// the calls themselves with their masked turns and labels, and the pipeline that is filling it, live.
export function DatasetPage() {
  const api = useMemo(getDatasetApi, []);
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") === "calls" ? "calls" : "overview";
  const [summary, setSummary] = useState<DatasetSummary | null>(null);
  const [error, setError] = useState<Error | null>(null);
  useEffect(() => { api.summary().then(setSummary, (e: Error) => setError(e)); }, [api]);

  const go = (patch: Record<string, string | null>) => setParams((p) => { const n = new URLSearchParams(p); for (const [k, v] of Object.entries(patch)) v === null ? n.delete(k) : n.set(k, v); return n; }, { replace: true });
  const filters: CallFilters = { source: params.get("source") ?? undefined, kind: params.get("kind") ?? undefined, language: params.get("language") ?? undefined, quality: params.get("quality") ?? undefined, labelled: (params.get("labelled") as CallFilters["labelled"]) ?? undefined };
  // one update for the filters and for closing the open call: two separate updates in the same tick would overwrite each other
  const setFilters = (f: CallFilters) => go({ source: f.source ?? null, kind: f.kind ?? null, language: f.language ?? null, quality: f.quality ?? null, labelled: f.labelled ?? null, call: null });

  const header = (
    <PageHeader title="Dataset" description="The calls the models learn from: what is in them, how much is labelled, and the run that is filling it.">
      {api.isMock && <p role="status" className="mb-3 rounded-input border border-warning-fg/30 bg-warning-bg px-3 py-1.5 text-xs text-warning-fg">Mock data: a built-in fake dataset. Open <code>/dataset?mock=0</code> for the real one.</p>}
      <PipelinePanel api={api} />
      <div role="tablist" aria-label="Dataset sections" className="mt-3 flex gap-1 border-b border-border">
        {([["overview", "Overview"], ["calls", "Calls"]] as const).map(([k, label]) => (
          <button key={k} role="tab" type="button" aria-selected={tab === k} onClick={() => go({ tab: k === "overview" ? null : k, call: null })} className={cn("-mb-px rounded-t-input border-b-2 px-3 py-2 text-sm font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring", tab === k ? "border-accent text-accent" : "border-transparent text-muted hover:text-text")}>{label}{k === "calls" && summary ? <span className="tabular ml-1.5 text-xs text-subtle">{countText(summary.calls)}</span> : null}</button>
        ))}
      </div>
    </PageHeader>
  );

  if (tab === "calls") return <CallsView api={api} header={header} summary={summary} filters={filters} onFilters={setFilters} id={params.get("call")} onOpen={(id) => go({ call: id })} />;

  const s = summary;
  const kinds = s ? Object.keys(s.by_kind).length : 0;
  return (
    <div className="mx-auto w-full max-w-[1600px] px-4 py-4 md:px-6">
      {header}
      {error && <ErrorState error={error} onRetry={() => { setError(null); api.summary().then(setSummary, (e: Error) => setError(e)); }} />}
      {!s && !error && <div className="space-y-3" aria-busy="true" aria-label="Loading the dataset"><Skeleton className="h-20 w-full" /><Skeleton className="h-48 w-full" /></div>}
      {s && (
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-2 sm:[grid-template-columns:repeat(auto-fit,minmax(10rem,1fr))]" aria-label="Key numbers">
            <Tile label="Calls" value={countText(s.calls)} foot={s.training_calls != null ? `${countText(s.training_calls)} in training · ${kinds} kinds` : `${kinds} kind${kinds === 1 ? "" : "s"}`} />
            <Tile label="Turns" value={countText(s.turns)} foot={s.calls ? `${(s.turns / s.calls).toFixed(1)} per call` : undefined} />
            <Tile label="Labelled" value={s.labelled_pct == null ? "–" : pctOf(Math.round(s.labelled_pct * 1000), 1000)} bar={s.labelled_pct} foot={s.labelled_turns != null && s.labelled_total != null ? `${countText(s.labelled_turns)} of ${countText(s.labelled_total)} training turns` : undefined} />
            <Tile label="Good quality" value={pctOf(s.by_quality.good ?? 0, (s.by_quality.good ?? 0) + (s.by_quality.average ?? 0) + (s.by_quality.bad ?? 0))} foot={`${countText(s.by_quality.good ?? 0)} of ${countText((s.by_quality.good ?? 0) + (s.by_quality.average ?? 0) + (s.by_quality.bad ?? 0))} rated calls`} />
          </div>
          <div className="grid gap-4 lg:grid-cols-3">
            <QualityBar data={s.by_quality} />
            <BarList title="By kind" data={s.by_kind} />
            <BarList title="By source" data={s.by_source} />
          </div>
          <div className="grid gap-4 lg:grid-cols-3">
            <BarList title="Label kinds" data={s.by_label_kind} unit="labels" />
            <BarList title="Languages" data={s.languages} unit="turns" name={langName} />
            <BarList title="Customer labels" data={s.labels.customer_intent} unit="labels" name={labelName} />
            <BarList title="Agent act labels" data={s.labels.agent_act} unit="labels" name={labelName} />
          </div>
        </div>
      )}
    </div>
  );
}
