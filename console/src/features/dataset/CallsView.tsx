import { useCallback, useEffect, useState } from "react";
import { ArrowLeft, Check, Database, Minus, X } from "lucide-react";
import { MasterDetail } from "@/components/MasterDetail";
import { Button, ErrorState, Skeleton, StatusPill } from "@/design-system";
import { cn } from "@/lib/cn";
import type { CallFilters, DatasetApi, DatasetCall, DatasetCallDetail, DatasetSummary, Quality } from "@/lib/dataset";
import { formatTime } from "@/lib/format";
import { callTitle, countText, langName, lengthText, nice } from "./model";
import { qualityLabel } from "./Charts";

const PAGE = 50;
const QICON: Record<Quality, { Icon: typeof Check; tone: "success" | "warning" | "danger" }> = { good: { Icon: Check, tone: "success" }, average: { Icon: Minus, tone: "warning" }, bad: { Icon: X, tone: "danger" } };
const QualityPill = ({ q }: { q: Quality | null }) => { if (!q) return null; const { Icon, tone } = QICON[q]; return <StatusPill tone={tone} className="normal-case"><Icon className="h-3 w-3" aria-hidden />{qualityLabel(q)}</StatusPill>; };
const sel = "h-8 w-full rounded-input border border-border bg-surface px-2 text-sm text-text";

function Filters({ f, onChange, summary }: { f: CallFilters; onChange: (f: CallFilters) => void; summary: DatasetSummary | null }) {
  const opt = (rec: Record<string, number> | undefined) => Object.keys(rec ?? {}).sort();
  const one = (id: keyof CallFilters, label: string, options: [string, string][]) => (
    <label className="min-w-0 text-xs text-muted" htmlFor={`f-${id}`}>{label}
      <select id={`f-${id}`} value={f[id] ?? ""} onChange={(e) => onChange({ ...f, [id]: e.target.value || undefined })} className={cn(sel, "mt-0.5")}>
        <option value="">Any</option>{options.map(([v, t]) => <option key={v} value={v}>{t}</option>)}
      </select>
    </label>
  );
  return (
    <div className="sticky top-0 z-10 grid grid-cols-2 gap-2 rounded-card border border-border bg-surface p-3 shadow-e-sm" role="group" aria-label="Filter calls">
      {one("source", "Source", opt(summary?.by_source).map((s) => [s, nice(s)]))}
      {one("kind", "Kind", opt(summary?.by_kind).map((s) => [s, nice(s)]))}
      {one("language", "Language", opt(summary?.languages).map((s) => [s, langName(s)]))}
      {one("quality", "Quality", [["good", "Good"], ["average", "Average"], ["bad", "Bad"]])}
      {one("labelled", "Labelled", [["yes", "Labelled"], ["no", "Not labelled"]])}
    </div>
  );
}

function CallDetail({ api, id, onBack }: { api: DatasetApi; id: string; onBack: () => void }) {
  const [c, setC] = useState<DatasetCallDetail | null>(null);
  const [err, setErr] = useState<Error | null>(null);
  useEffect(() => { let ok = true; setC(null); setErr(null); api.call(id).then((x) => ok && setC(x), (e: Error) => ok && setErr(e)); return () => { ok = false; }; }, [api, id]);
  const back = <button type="button" onClick={onBack} className="mb-2 inline-flex items-center gap-1.5 text-sm font-medium text-accent hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring lg:hidden"><ArrowLeft className="h-4 w-4" aria-hidden />All calls</button>;
  if (err) return <div>{back}<ErrorState error={err} /></div>;
  if (!c) return <div aria-busy="true" aria-label="Loading the call">{back}<Skeleton className="h-6 w-56" /><Skeleton className="mt-4 h-64 w-full" /></div>;
  return (
    <div className="space-y-3">
      <div>
        {back}
        <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
          <h3 className="text-lg font-semibold leading-tight">{callTitle(c) || c.id}</h3>
          <QualityPill q={c.quality} />
          <StatusPill tone={c.labelled ? "success" : "neutral"} className="normal-case">{c.labelled ? "Labelled" : "Not labelled"}</StatusPill>
          <span className="tabular ml-auto text-xs text-subtle">{c.id}{c.at ? ` · ${formatTime(Date.parse(c.at) / 1000)}` : ""}</span>
        </div>
        <p className="tabular mt-1 text-sm text-muted">{countText(c.turns)} turns · {lengthText(c.duration_s)} · text is masked: names and numbers are replaced</p>
      </div>
      <div className="overflow-hidden rounded-card border border-border bg-surface">
        <div className="hidden grid-cols-[5rem_minmax(0,1fr)_15rem] gap-x-4 border-b border-border bg-surface-2 px-4 py-2 text-[11px] font-medium uppercase tracking-wide text-subtle sm:grid"><span>Who</span><span>Said (masked)</span><span>Label</span></div>
        <ol className="divide-y divide-border" aria-label="Turns">
          {c.turn_list.map((t) => {
            return (
              <li key={t.index} className="grid gap-x-4 gap-y-1 px-4 py-2.5 sm:grid-cols-[5rem_minmax(0,1fr)_15rem]">
                <span className={cn("text-xs font-medium uppercase tracking-wide", t.speaker === "customer" ? "text-accent" : "text-muted")}>{t.speaker === "agent" ? "Agent" : t.speaker === "customer" ? "Customer" : "Other"}</span>
                <span className="min-w-0 break-words text-sm">{t.text || "—"}</span>
                <span className="flex flex-wrap items-start gap-1">
                  {t.labels.length === 0 && <span className="text-xs text-subtle">{c.labelled ? "—" : "not labelled"}</span>}
                  {t.labels.map((l, i) => (
                    <StatusPill key={i} tone={l.kind === "objection" ? "warning" : l.kind === "agent_act" || l.kind === "other" ? "neutral" : "info"} className="normal-case" >
                      <span title={`${nice(l.kind)}${l.source ? `, by ${l.source}` : ""}${l.worked === true ? ", it worked" : l.worked === false ? ", it did not work" : ""}`}>{nice(l.label)}<span className="ml-1 text-[11px] opacity-70">{l.kind.replace(/_/g, " ")}</span></span>
                      {l.worked === true && <Check className="h-3 w-3" aria-label="worked" />}{l.worked === false && <X className="h-3 w-3" aria-label="did not work" />}
                    </StatusPill>
                  ))}
                </span>
              </li>
            );
          })}
          {c.turn_list.length === 0 && <li className="px-4 py-6 text-sm text-muted">No turns recorded for this call.</li>}
        </ol>
      </div>
    </div>
  );
}

// Browse the calls in the dataset (filter by source, kind, quality, labelled) and open one to read its masked turns with their labels.
export function CallsView({ api, header, summary, filters, onFilters, id, onOpen }: { api: DatasetApi; header: React.ReactNode; summary: DatasetSummary | null; filters: CallFilters; onFilters: (f: CallFilters) => void; id: string | null; onOpen: (id: string | null) => void }) {
  const [rows, setRows] = useState<DatasetCall[] | null>(null);
  const [total, setTotal] = useState(0);
  const [err, setErr] = useState<Error | null>(null);
  const [more, setMore] = useState(false);
  const key = JSON.stringify(filters);
  const load = useCallback((offset: number) => api.calls(filters, offset, PAGE).then((r) => { setRows((cur) => (offset === 0 || !cur ? r.calls : [...cur, ...r.calls])); setTotal(r.total); setErr(null); }, (e: Error) => setErr(e)), [api, key]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { setRows(null); void load(0); }, [load]);

  const left = (
    <div className="space-y-2.5">
      <Filters f={filters} onChange={onFilters} summary={summary} />
      {err && <ErrorState error={err} onRetry={() => void load(0)} />}
      {!rows && !err && <div className="space-y-2" aria-busy="true" aria-label="Loading the calls">{Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-14 w-full" />)}</div>}
      {rows && rows.length === 0 && <p className="rounded-card border border-border bg-surface p-4 text-sm text-muted">No calls match these filters.</p>}
      {rows && rows.length > 0 && (
        <>
          <p className="tabular px-1 text-xs text-subtle">{countText(total)} call{total === 1 ? "" : "s"}</p>
          <ul className="divide-y divide-border overflow-hidden rounded-card border border-border bg-surface" aria-label="Calls">
            {rows.map((c) => (
              <li key={c.id}>
                <button type="button" onClick={() => onOpen(c.id)} aria-current={c.id === id ? "true" : undefined} className={cn("block w-full border-l-2 px-3 py-2 text-left hover:bg-surface-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring", c.id === id ? "border-accent bg-accent-soft" : "border-transparent")}>
                  <span className="flex flex-wrap items-center gap-x-2 gap-y-1"><span className="tabular text-sm font-medium">{c.id}</span><QualityPill q={c.quality} />{!c.labelled && <span className="text-xs text-subtle">not labelled</span>}</span>
                  <span className="tabular mt-0.5 block truncate text-xs text-muted">{[c.kind && nice(c.kind), c.source, c.language, c.turns != null ? `${c.turns} turns` : null, lengthText(c.duration_s)].filter(Boolean).join(" · ")}</span>
                </button>
              </li>
            ))}
          </ul>
          {rows.length < total && <Button size="sm" variant="secondary" loading={more} onClick={() => { setMore(true); void load(rows.length).finally(() => setMore(false)); }}>Show more ({total - rows.length} left)</Button>}
        </>
      )}
    </div>
  );
  return (
    <MasterDetail header={header} list={left} selected={!!id} listWidth={400}
      detail={id ? <CallDetail key={id} api={api} id={id} onBack={() => onOpen(null)} /> : null}
      empty={<div className="flex h-full min-h-[320px] flex-col items-center justify-center rounded-card border border-dashed border-border bg-surface px-6 py-16 text-center"><Database className="mb-3 h-7 w-7 text-subtle" aria-hidden /><p className="text-sm font-medium">Select a call</p><p className="mt-1 max-w-sm text-sm text-muted">Pick a call on the left to read its turns, with what the customer meant and what the agent did on each.</p></div>} />
  );
}
