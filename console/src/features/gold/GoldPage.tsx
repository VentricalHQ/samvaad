import { useCallback, useEffect, useMemo, useState } from "react";
import { ArrowLeft, Check, SkipForward, Tag, Undo2 } from "lucide-react";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { MasterDetail } from "@/components/MasterDetail";
import { PageHeader } from "@/components/PageHeader";
import { Button, ErrorState, Skeleton, StatusPill } from "@/design-system";
import { cn } from "@/lib/cn";
import type { GoldList, GoldProgress } from "@/lib/gold";
import { getGoldApi } from "@/lib/goldApi";
import { useMedia } from "@/lib/useMedia";
import { type Filter, groupLabels, inFilter, labelName, nextTodo, quickPicks } from "./model";

const SKIP_KEY = "voice.ui.gold.skipped";
const readSkipped = (): Set<string> => { try { return new Set(JSON.parse(localStorage.getItem(SKIP_KEY) ?? "[]")); } catch { return new Set(); } };
const writeSkipped = (s: Set<string>) => { try { localStorage.setItem(SKIP_KEY, JSON.stringify([...s].slice(-500))); } catch { /* storage unavailable */ } };

// Label the gold set: each candidate line with the agent's line before it and the AI's guess already chosen. Confirm or pick the right
// label; the confirmed lines become a benchmark. Keys: 1-9 pick, Enter confirms, s skips, u undoes the last one, j/k move.
export function GoldPage() {
  const api = useMemo(getGoldApi, []);
  const desktop = useMedia("(min-width: 1024px)");
  const [data, setData] = useState<GoldList | null>(null);
  const [progress, setProgress] = useState<GoldProgress | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [filter, setFilter] = useState<Filter>("todo");
  const [skipped, setSkipped] = useState<Set<string>>(readSkipped);
  const [currentId, setCurrentId] = useState<string | null>(null);
  const [choice, setChoice] = useState<string | null>(null);
  const [history, setHistory] = useState<string[]>([]); // confirmed this visit, for Undo
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  const load = useCallback(() => {
    setError(null);
    void Promise.all([api.list(), api.progress()]).then(([l, p]) => { setData(l); setProgress(p); }, (e: Error) => setError(e));
  }, [api]);
  useEffect(load, [load]);

  const cands = data?.candidates ?? [];
  const labels = data?.labels ?? [];
  const shown = useMemo(() => cands.filter((c) => inFilter(c, filter, skipped)), [cands, filter, skipped]);
  const counts = useMemo(() => ({ todo: cands.filter((c) => inFilter(c, "todo", skipped)).length, done: cands.filter((c) => c.label).length, skipped: cands.filter((c) => inFilter(c, "skipped", skipped)).length }), [cands, skipped]);
  const current = shown.find((c) => c.id === currentId) ?? (desktop ? shown[0] ?? null : null);
  const picks = useMemo(() => quickPicks(current?.llm_label ?? null, labels, progress?.by_label), [current?.llm_label, labels, progress?.by_label]);

  // The AI's guess (or the confirmed label) is chosen when an item opens.
  useEffect(() => { setChoice(current?.label ?? current?.llm_label ?? null); setNote(null); }, [current?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const setLabel = (id: string, label: string | null) => setData((d) => (d ? { ...d, candidates: d.candidates.map((c) => (c.id === id ? { ...c, label } : c)) } : d));

  const confirm = async () => {
    if (!current || !choice || busy) return;
    setBusy(true); setNote(null);
    try {
      const p = await api.confirm(current.id, choice);
      setLabel(current.id, choice); setProgress(p); setHistory((h) => [...h, current.id]);
      const unskipped = new Set(skipped); unskipped.delete(current.id); setSkipped(unskipped); writeSkipped(unskipped);
      const after = data ? { ...data, candidates: data.candidates.map((c) => (c.id === current.id ? { ...c, label: choice } : c)) } : null;
      setCurrentId((after ? nextTodo(after.candidates, current.id, unskipped) : null)?.id ?? null);
    } catch (e) { setNote(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); }
  };

  const skip = () => {
    if (!current) return;
    const n = new Set(skipped).add(current.id); setSkipped(n); writeSkipped(n);
    setCurrentId(nextTodo(cands, current.id, n)?.id ?? null);
  };

  const undo = async () => {
    const id = history[history.length - 1];
    if (!id || busy) return;
    setBusy(true); setNote(null);
    try {
      const p = await api.confirm(id, null);
      setLabel(id, null); setProgress(p); setHistory((h) => h.slice(0, -1));
      if (filter === "done") setFilter("todo");
      setCurrentId(id);
    } catch (e) { setNote(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); }
  };

  // Keyboard: 1-9 pick a label, Enter confirms it, s skips, u undoes the last confirmation, j/k move.
  useEffect(() => {
    const onKey = (ev: KeyboardEvent) => {
      if (ev.metaKey || ev.ctrlKey || ev.altKey) return;
      if ((ev.target as HTMLElement | null)?.closest("input, textarea, select, [contenteditable='true']")) return;
      if (/^[1-9]$/.test(ev.key)) { const l = picks[Number(ev.key) - 1]; if (l) { ev.preventDefault(); setChoice(l); } }
      else if (ev.key === "Enter" && !(ev.target as HTMLElement | null)?.closest("button, a")) { ev.preventDefault(); void confirm(); }
      else if (ev.key === "s") skip();
      else if (ev.key === "u") void undo();
      else if (ev.key === "j" || ev.key === "k" || ev.key === "ArrowDown" || ev.key === "ArrowUp") {
        ev.preventDefault();
        const i = shown.findIndex((c) => c.id === current?.id);
        const n = shown[Math.min(shown.length - 1, Math.max(0, (i < 0 ? -1 : i) + (ev.key === "j" || ev.key === "ArrowDown" ? 1 : -1)))];
        if (n) { setCurrentId(n.id); document.querySelector(`[data-gold-id="${n.id}"]`)?.scrollIntoView({ block: "nearest" }); }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const pct = progress && progress.candidates ? Math.round((progress.confirmed / progress.candidates) * 100) : 0;
  const header = (
    <PageHeader title="Gold set" description="Confirm the right label for each customer line. The confirmed lines become a benchmark the models are scored on.">
      {api.isMock && <p role="status" className="mb-3 rounded-input border border-warning-fg/30 bg-warning-bg px-3 py-1.5 text-xs text-warning-fg">Mock data: a built-in fake set that saves nothing. Open <code>/gold?mock=0</code> for the real one.</p>}
      {progress && (
        <div className="flex flex-wrap items-center gap-x-5 gap-y-2" aria-label="Progress">
          <p className="tabular text-md font-semibold" aria-label={`${progress.confirmed} of ${progress.candidates} confirmed`}>{progress.confirmed}/{progress.candidates}<span className="ml-1.5 text-sm font-normal text-muted">confirmed</span></p>
          <div className="h-2 min-w-[10rem] flex-1 overflow-hidden rounded-pill bg-surface-2" role="progressbar" aria-valuemin={0} aria-valuemax={progress.candidates} aria-valuenow={progress.confirmed}><div className={cn("h-full", progress.active ? "bg-success-fg" : "bg-accent")} style={{ width: `${pct}%` }} /></div>
          <p className="tabular text-xs text-muted">{progress.active ? "Gold is active as a benchmark" : `${Math.max(0, progress.target - progress.confirmed)} more until gold is a benchmark (${progress.target})`}{progress.agree_with_llm_pct != null && ` · agrees with the AI ${progress.agree_with_llm_pct}%`}</p>
        </div>
      )}
    </PageHeader>
  );

  const chip = (on: boolean) => cn("rounded-pill border px-2.5 py-0.5 text-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring", on ? "border-accent bg-accent-soft font-medium text-accent" : "border-border bg-surface text-muted hover:text-text");
  const left = (
    <div className="space-y-2.5">
      <div role="group" aria-label="Show" className="sticky top-0 z-10 flex flex-wrap items-center gap-1 rounded-card border border-border bg-surface px-3 py-2 shadow-e-sm">
        {([["todo", `To label ${counts.todo}`], ["done", `Confirmed ${counts.done}`], ["skipped", `Skipped ${counts.skipped}`], ["all", "All"]] as const).map(([f, t]) => <button key={f} type="button" aria-pressed={filter === f} onClick={() => { setFilter(f); setCurrentId(null); }} className={chip(filter === f)}>{t}</button>)}
      </div>
      {!data && !error && <div className="space-y-2" aria-busy="true" aria-label="Loading the candidates">{Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-14 w-full" />)}</div>}
      {error && <ErrorState error={error} onRetry={load} />}
      {data && shown.length === 0 && <p className="rounded-card border border-border bg-surface p-4 text-sm text-muted">{filter === "todo" ? (counts.skipped ? "Nothing left to label. Skipped lines are under Skipped." : "Nothing left to label. Well done.") : "Nothing here."}</p>}
      {shown.length > 0 && (
        <ul className="divide-y divide-border overflow-hidden rounded-card border border-border bg-surface" aria-label="Candidates">
          {shown.map((c) => {
            const on = c.id === current?.id;
            return (
              <li key={c.id} data-gold-id={c.id}>
                <button type="button" onClick={() => setCurrentId(c.id)} aria-current={on ? "true" : undefined} className={cn("block w-full border-l-2 px-3 py-2 text-left hover:bg-surface-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring", on ? "border-accent bg-accent-soft" : "border-transparent")}>
                  <span className="block truncate text-sm">“{c.text}”</span>
                  <span className="mt-1 flex flex-wrap items-center gap-1.5 text-xs">
                    {c.label ? <StatusPill tone="success" className="normal-case"><Check className="h-3 w-3" aria-hidden />{labelName(c.label)}</StatusPill> : <span className="text-muted">AI: {c.llm_label ? labelName(c.llm_label) : "no guess"}</span>}
                    {c.label && c.llm_label && c.label !== c.llm_label && <span className="text-subtle">AI said {labelName(c.llm_label)}</span>}
                    {!c.label && skipped.has(c.id) && <span className="text-subtle">skipped</span>}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      )}
      <p className="hidden px-1 text-xs text-subtle lg:block">Keys: <kbd>1</kbd>-<kbd>9</kbd> pick · <kbd>Enter</kbd> confirm · <kbd>s</kbd> skip · <kbd>u</kbd> undo · <kbd>j</kbd>/<kbd>k</kbd> move</p>
    </div>
  );

  const groups = groupLabels(labels);
  const right = current ? (
    <div className="space-y-4">
      <button type="button" onClick={() => setCurrentId(null)} className="inline-flex items-center gap-1.5 text-sm font-medium text-accent hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring lg:hidden"><ArrowLeft className="h-4 w-4" aria-hidden />All lines</button>
      <section aria-label="The line" className="space-y-2 rounded-card border border-border bg-surface p-4">
        {current.prev_customer && <p className="text-sm text-muted"><span className="mr-2 text-xs font-medium uppercase tracking-wide text-subtle">Customer before</span>{current.prev_customer}</p>}
        <p className="text-sm text-muted"><span className="mr-2 text-xs font-medium uppercase tracking-wide text-subtle">Agent</span>{current.prev ?? "—"}</p>
        <p className="text-md"><span className="mr-2 text-xs font-medium uppercase tracking-wide text-subtle">Customer</span><span className="rounded-sm bg-accent-soft px-1">“{current.text}”</span></p>
      </section>

      <section aria-label="Pick the label" className="space-y-3 rounded-card border border-border bg-surface p-4">
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span className="font-medium">What does the customer mean?</span>
          {current.llm_label && <span className="text-xs text-muted">The AI guessed <strong className="font-medium text-text">{labelName(current.llm_label)}</strong>, already chosen.</span>}
          {current.label && <StatusPill tone="success" className="normal-case">Confirmed: {labelName(current.label)}</StatusPill>}
        </div>
        <div role="group" aria-label="Quick picks" className="flex flex-wrap gap-1.5">
          {picks.map((l, i) => (
            <button key={l} type="button" aria-pressed={choice === l} onClick={() => setChoice(l)} className={cn("inline-flex items-center gap-1.5 rounded-input border px-2.5 py-1.5 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring", choice === l ? "border-accent bg-accent-soft font-medium text-accent" : "border-border bg-surface hover:bg-surface-2")}>
              <kbd className="tabular rounded-sm bg-surface-2 px-1 text-xs text-muted">{i + 1}</kbd>{labelName(l)}{l === current.llm_label && <span className="text-[11px] text-subtle">AI</span>}
            </button>
          ))}
        </div>
        <details>
          <summary className="cursor-pointer text-sm font-medium text-accent">All labels</summary>
          <div className="mt-2 space-y-2.5">
            {groups.map((g) => (
              <div key={g.id}><p className="mb-1 text-[11px] font-medium uppercase tracking-wide text-subtle">{g.title}</p>
                <div className="flex flex-wrap gap-1.5">{g.labels.map((l) => <button key={l} type="button" aria-pressed={choice === l} onClick={() => setChoice(l)} className={chip(choice === l)}>{labelName(l)}</button>)}</div></div>
            ))}
          </div>
        </details>
        {note && <p role="alert" className="text-sm text-danger-fg">{note}</p>}
        <div className="flex flex-wrap items-center gap-2 border-t border-border pt-3">
          <Button size="sm" loading={busy} disabled={!choice} onClick={() => void confirm()}><Check className="h-3.5 w-3.5" />{current.label ? "Change to" : "Confirm"} {choice ? labelName(choice) : ""}</Button>
          <Button size="sm" variant="secondary" disabled={busy || !!current.label} onClick={skip} title="Leave it for later"><SkipForward className="h-3.5 w-3.5" />Skip</Button>
          <Button size="sm" variant="ghost" disabled={busy || history.length === 0} onClick={() => void undo()} title="Take back the last confirmation"><Undo2 className="h-3.5 w-3.5" />Undo</Button>
        </div>
      </section>
    </div>
  ) : null;

  return (
    <MasterDetail
      header={header}
      list={left}
      detail={right && <ErrorBoundary key={current?.id} compact label="This line">{right}</ErrorBoundary>}
      selected={!!current}
      listWidth={420}
      empty={<div className="flex h-full min-h-[320px] flex-col items-center justify-center rounded-card border border-dashed border-border bg-surface px-6 py-16 text-center"><Tag className="mb-3 h-7 w-7 text-subtle" aria-hidden /><p className="text-sm font-medium">{data && counts.todo === 0 ? "Nothing left to label" : "Select a line"}</p><p className="mt-1 max-w-md text-sm text-muted">Pick a line on the left. The AI's guess is already chosen: press Enter to confirm it, or choose another label first.</p></div>}
    />
  );
}
