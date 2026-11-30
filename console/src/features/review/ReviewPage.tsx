import { SamvadCorrections } from "./SamvadCorrections";
import { NewQuestions } from "./NewQuestions";
import { NewReplies } from "./NewReplies";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ArrowLeft, Check, Inbox, Upload, X } from "lucide-react";
import { StateBanner } from "@/components/StateBanner";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { MasterDetail } from "@/components/MasterDetail";
import { PageHeader } from "@/components/PageHeader";
import { Button, Disclosure, ErrorState, Skeleton, StatusPill } from "@/design-system";
import { useCall } from "@/features/call/CallProvider";
import { cn } from "@/lib/cn";
import { useMedia } from "@/lib/useMedia";
import { formatTime } from "@/lib/format";
import { getObjectionsApi } from "@/lib/objectionsApi";
import type { LearningRun, ObjEntry } from "@/lib/objections";
import { formatInr, groupTypes, inboxItems } from "../objections/model";
import { useLibrary } from "../objections/useLibrary";
import { AnswerCard } from "./AnswerCard";
import { RecognitionExamples } from "./RecognitionExamples";
import { ReviewListRow } from "./ReviewListRow";
import { kindOf, matches, NO_FILTERS, type Filters } from "./rows";
import { WrittenAs } from "../objections/Converted";
import { defaultMeaning, planSave, type Plan } from "./meaning";
import { ReviewedList } from "./ReviewedList";
import { useReviewCount } from "./ReviewCount";
import { saveLesson } from "./save";
import { TeachCard } from "./TeachCard";
import { UploadPanel } from "../human/UploadPanel";

const SKIP_KEY = "voice.ui.review.skipped";
const readSkipped = (): Set<string> => { try { return new Set(JSON.parse(localStorage.getItem(SKIP_KEY) ?? "[]")); } catch { return new Set(); } };
const writeSkipped = (s: Set<string>) => { try { localStorage.setItem(SKIP_KEY, JSON.stringify([...s].slice(-200))); } catch { /* storage unavailable */ } };

function Loading() {
  return <div className="space-y-3" aria-busy="true" aria-label="Loading the review list">{Array.from({ length: 3 }).map((_, i) => <Skeleton key={i} className="h-56 w-full" />)}</div>;
}

// Review: the lessons and answers the AI proposed, each a short form for teaching the bot, plus what has been decided.
export function ReviewPage() {
  const api = useMemo(() => getObjectionsApi(), []);
  const library = useLibrary(api);
  const { lastLearning } = useCall();
  const { setCount } = useReviewCount();
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") === "reviewed" ? "reviewed" : params.get("tab") === "examples" ? "examples" : params.get("tab") === "samvad" ? "samvad" : params.get("tab") === "newq" ? "newq" : params.get("tab") === "newr" ? "newr" : "todo";
  const [extra, setExtra] = useState<ReactNode>(null); // header actions handed up by the Recognition examples tab
  const [skipped, setSkipped] = useState<Set<string>>(readSkipped);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [toast, setToast] = useState<{ entry?: ObjEntry; text: string } | null>(null);
  const [currentId, setCurrentId] = useState<string | null>(null); // the item shown on the right
  const desktop = useMedia("(min-width: 1024px)");
  const [filters, setFilters] = useState<Filters>(NO_FILTERS);
  const [uploadOpen, setUploadOpen] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [bulk, setBulk] = useState<{ busy: boolean; message: string | null }>({ busy: false, message: null });
  const [runs, setRuns] = useState<LearningRun[] | null>(null);
  const [reviewedKey, setReviewedKey] = useState(0);

  useEffect(() => { if (lastLearning) library.refresh(); }, [lastLearning?.key]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { api.runs().then(setRuns, () => setRuns(null)); }, [api, lastLearning?.key]);

  const lib = library.state.status === "ready" ? library.state.lib : null;
  const groups = useMemo(() => (lib ? groupTypes(lib.types, lib.groups) : { objections: [], intents: [], questions: [] }), [lib]);
  const inbox = useMemo(() => (lib ? inboxItems(lib.items) : []), [lib]);
  useEffect(() => { if (lib) setCount(inbox.length); }, [lib, inbox.length, setCount]);

  const active = inbox.filter((e) => !skipped.has(e.id));
  const later = inbox.filter((e) => skipped.has(e.id));
  const visible = active.filter((e) => matches(e, filters));
  const counts = { lessons: active.filter((e) => kindOf(e) === "lesson").length, answers: active.filter((e) => kindOf(e) === "answer").length };

  useEffect(() => { setPicked((p) => new Set([...p].filter((id) => active.some((e) => e.id === id)))); }, [inbox.length, skipped]); // eslint-disable-line react-hooks/exhaustive-deps

  // After an item is decided or skipped, move to its neighbour. On desktop the first item is open by default; on a phone the list comes first.
  const advance = (id: string) => {
    const i = visible.findIndex((x) => x.id === id);
    setCurrentId((visible[i + 1] ?? visible[i - 1])?.id ?? null);
  };
  const current = visible.find((e) => e.id === currentId) ?? (desktop ? visible[0] ?? null : null);
  const decided = (e: ObjEntry) => { if (e.status === "rejected") library.drop(e.id); else library.upsert(e); setReviewedKey((k) => k + 1); advance(e.id); };
  const skip = (id: string) => { advance(id); const n = new Set(skipped).add(id); setSkipped(n); writeSkipped(n); };
  const unskip = (id: string) => { const n = new Set(skipped); n.delete(id); setSkipped(n); writeSkipped(n); };
  const toggle = (id: string, on: boolean) => setPicked((p) => { const n = new Set(p); on ? n.add(id) : n.delete(id); return n; });
  const allOn = active.length > 0 && picked.size === active.length;

  // What Enter (or "Save selected") does without opening the item: a lesson is saved with the reviewer's meaning and no
  // extra answer; a proposed answer is approved as it stands.
  const quickPlan = (e: ObjEntry): Plan => (kindOf(e) === "answer" ? { action: "approve" } : planSave(e, defaultMeaning(e), ""));
  const quickSave = async (e: ObjEntry) => {
    setNote(null);
    try { await saveLesson(api, e, quickPlan(e), { decided }); } catch (err) { setNote(err instanceof Error ? err.message : String(err)); }
  };

  // Save several at once, each with the reviewer's own meaning and no extra answer.
  const saveSelected = async () => {
    const chosen = active.filter((e) => picked.has(e.id));
    setBulk({ busy: true, message: null });
    const results = await Promise.allSettled(chosen.map((e) => saveLesson(api, e, quickPlan(e), { decided })));
    const failed = results.filter((r) => r.status === "rejected") as PromiseRejectedResult[];
    setBulk({ busy: false, message: failed.length === 0 ? `Saved ${chosen.length}.` : `Saved ${chosen.length - failed.length} of ${chosen.length}. ${failed[0].reason instanceof Error ? failed[0].reason.message : "Some failed."}` });
  };

  // Keyboard: j/k move, Enter saves with the pre-filled meaning (approves an answer), s skips.
  useEffect(() => {
    if (tab !== "todo") return;
    const onKey = (ev: KeyboardEvent) => {
      if (ev.metaKey || ev.ctrlKey || ev.altKey) return;
      const t = ev.target as HTMLElement | null;
      if (t?.closest("input, textarea, select, [contenteditable='true']")) return;
      const idx = visible.findIndex((x) => x.id === current?.id);
      const cur = idx >= 0 ? visible[idx] : null;
      if (ev.key === "j" || ev.key === "k") {
        ev.preventDefault();
        (document.activeElement as HTMLElement | null)?.blur?.();
        const n = visible[Math.min(visible.length - 1, Math.max(0, (idx < 0 ? -1 : idx) + (ev.key === "j" ? 1 : -1)))];
        if (n) { setCurrentId(n.id); document.querySelector(`[data-entry-id="${n.id}"]`)?.scrollIntoView({ block: "nearest" }); }
      } else if (ev.key === "Enter" && cur && !t?.closest("button, a")) { ev.preventDefault(); void quickSave(cur); }
      else if (ev.key === "s" && cur) skip(cur.id);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  useEffect(() => { if (!toast) return; const t = setTimeout(() => setToast(null), 10000); return () => clearTimeout(t); }, [toast]);

  const setTab = (t: "todo" | "reviewed" | "examples" | "samvad" | "newq" | "newr") => setParams(t === "todo" ? {} : { tab: t });

  const header = (
    <PageHeader
      title="Review"
      description="Teach the bot from what the AI noticed on real calls. Only approved entries are used on calls."
      actions={<>{tab === "examples" && extra}<Button size="sm" variant="secondary" aria-expanded={uploadOpen} onClick={() => setUploadOpen((o) => !o)}><Upload className="h-3.5 w-3.5" />Upload a call</Button></>}
    >
      {api.isMock && <p role="status" className="mb-3 rounded-input border border-warning-fg/30 bg-warning-bg px-3 py-1.5 text-xs text-warning-fg">Mock data: a built-in fake library, not the server. Open <code>/review?mock=0</code> for the real one.</p>}
      {lib && tab === "todo" && (
        <div className="mb-3">
          <StateBanner icon={Inbox} tone={inbox.length > 0 ? "info" : "success"}
            title={inbox.length > 0 ? `${inbox.length} ${inbox.length === 1 ? "item is" : "items are"} waiting for your review` : "Nothing is waiting for review"}
            detail={inbox.length > 0 ? `${counts.lessons} lesson${counts.lessons === 1 ? "" : "s"} for the bot to recognise and ${counts.answers} proposed answer${counts.answers === 1 ? "" : "s"} for it to say. Enter saves the AI's pick, s skips.` : "New lessons appear here after calls are analysed, or when you upload a call."} />
        </div>
      )}
      <UploadPanel open={uploadOpen} onOpenChange={setUploadOpen} onLearned={() => { library.refresh(); }} />
      <div role="tablist" aria-label="Review" className="flex gap-1 border-b border-border">
        {([["todo", `To review`, inbox.length], ["reviewed", "Reviewed", null], ["examples", "Recognition examples", null], ["samvad", "Samvaad corrections", null], ["newq", "New questions", null], ["newr", "New replies to approve", null]] as const).map(([id, label, n]) => (
          <button key={id} role="tab" type="button" aria-selected={tab === id} onClick={() => setTab(id)}
            className={cn("-mb-px flex items-center gap-2 border-b-2 px-3 py-2 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring", tab === id ? "border-accent font-medium text-accent" : "border-transparent text-muted hover:text-text")}>
            {label}
            {n !== null && n > 0 && <span className="tabular rounded-pill bg-warning-bg px-1.5 py-px text-xs font-medium text-warning-fg">{n}</span>}
          </button>
        ))}
      </div>
    </PageHeader>
  );

  const toastView = toast && (
    <div role="status" aria-live="polite" className="fixed bottom-4 right-4 z-[60] flex w-[min(26rem,calc(100vw-2rem))] items-start gap-3 rounded-card border border-border bg-surface p-4 shadow-e-lg">
      <Check className="mt-0.5 h-5 w-5 shrink-0 text-success-fg" aria-hidden />
      <div className="min-w-0 flex-1 text-sm">
        <p className="font-medium text-text">{toast.text}</p>
        {toast.entry && (<>
          <p className="mt-0.5 break-words text-text">“{toast.entry.text}”</p>
          <WrittenAs entry={toast.entry} />
          <p className="mt-1 text-xs text-muted">The bot will not say it until you approve it below.</p>
        </>)}
      </div>
      <button type="button" aria-label="Dismiss" onClick={() => setToast(null)} className="rounded-md p-1 text-subtle hover:bg-surface-2 hover:text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"><X className="h-4 w-4" /></button>
    </div>
  );

  // Recognition examples: what customers say that the bot RECOGNISES, in the same full-width frame.
  if (tab === "examples") {
    return (
      <div className="mx-auto w-full max-w-[1600px] px-4 py-4 md:px-6">
        {header}
        <RecognitionExamples lib={lib} loading={library.state.status === "loading"} error={library.state.status === "error" ? library.state.error : null} onRetry={library.reload} upsert={library.upsert} drop={library.drop} addMany={library.addMany} actions={setExtra} />
        {toastView}
      </div>
    );
  }

  if (tab === "newr") {
    return (
      <div className="mx-auto w-full max-w-[1600px] px-4 py-4 md:px-6">
        {header}
        <div className="mt-4"><NewReplies /></div>
        {toastView}
      </div>
    );
  }

  if (tab === "newq") {
    return (
      <div className="mx-auto w-full max-w-[1600px] px-4 py-4 md:px-6">
        {header}
        <div className="mt-4"><NewQuestions topics={groups.questions} /></div>
        {toastView}
      </div>
    );
  }

  if (tab === "samvad") {
    return (
      <div className="mx-auto w-full max-w-[1600px] px-4 py-4 md:px-6">
        {header}
        <div className="mt-4"><SamvadCorrections /></div>
        {toastView}
      </div>
    );
  }

  // The reviewed tab is a plain list, in the same full-width frame.
  if (tab === "reviewed") {
    return (
      <div className="mx-auto w-full max-w-[1600px] px-4 py-4 md:px-6">
        {header}
        {library.state.status === "loading" && <Loading />}
        {library.state.status === "error" && <ErrorState error={library.state.error} onRetry={library.reload} />}
        {lib && <ReviewedList key={reviewedKey} api={api} onChanged={() => library.refresh()} />}
        {toastView}
      </div>
    );
  }

  const checkbox = "h-4 w-4 accent-[var(--accent)]";
  const left = (
    <div className="space-y-2.5">
      {library.state.status === "loading" && <Loading />}
      {library.state.status === "error" && <ErrorState error={library.state.error} onRetry={library.reload} />}
      {lib && inbox.length > 0 && (
        <>
          <div className="sticky top-0 z-10 space-y-2 rounded-card border border-border bg-surface px-3 py-2.5 shadow-e-sm">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
              <label className="flex cursor-pointer items-center gap-2 text-sm"><input type="checkbox" checked={allOn} onChange={() => setPicked(allOn ? new Set() : new Set(active.map((e) => e.id)))} className={checkbox} />All <span className="tabular text-subtle">({active.length})</span></label>
              {picked.size > 0 && <Button size="sm" loading={bulk.busy} onClick={() => void saveSelected()} title="Saves each lesson with the meaning the reviewer suggested, and approves each proposed answer"><Check className="h-3.5 w-3.5" />Save {picked.size}</Button>}
              {bulk.message && <span role="status" className="text-xs text-muted">{bulk.message}</span>}
            </div>
            <Chips label="Show" value={filters.kind} onChange={(kind) => setFilters((f) => ({ ...f, kind }))} options={[["all", "All"], ["lesson", `Lessons ${counts.lessons}`], ["answer", `Answers ${counts.answers}`]]} />
            <Chips label="From" value={filters.source} onChange={(source) => setFilters((f) => ({ ...f, source }))} options={[["all", "Anywhere"], ["bot", "Bot"], ["human", "Human"], ["other", "Other"]]} />
            {note && <p role="alert" className="text-xs text-danger-fg">{note}</p>}
            <p className="hidden text-xs text-subtle lg:block">Keys: <kbd>j</kbd>/<kbd>k</kbd> move · <kbd>Enter</kbd> save or approve · <kbd>s</kbd> skip</p>
          </div>
          {visible.length === 0 && active.length > 0 && <p className="rounded-card border border-dashed border-border px-4 py-6 text-center text-sm text-muted">Nothing matches these filters. <button type="button" className="font-medium text-accent underline-offset-2 hover:underline" onClick={() => setFilters(NO_FILTERS)}>Clear filters</button></p>}
          <ul className="divide-y divide-border overflow-hidden rounded-card border border-border bg-surface" aria-label="To review">
            {visible.map((e) => <ReviewListRow key={e.id} entry={e} current={current?.id === e.id} selected={picked.has(e.id)} onSelect={(on) => toggle(e.id, on)} onOpen={() => setCurrentId(e.id)} />)}
          </ul>
          {later.length > 0 && (
            <Disclosure summary="Skipped for now" badge={later.length}>
              <ul className="divide-y divide-border">
                {later.map((e) => (
                  <li key={e.id} className="flex flex-wrap items-center gap-3 py-2 text-sm"><span className="min-w-0 flex-1 break-words text-muted">{e.text}</span><Button size="sm" variant="secondary" onClick={() => unskip(e.id)}>Review now</Button></li>
                ))}
              </ul>
            </Disclosure>
          )}
        </>
      )}
      {lib && inbox.length === 0 && <p className="rounded-card border border-border bg-surface p-4 text-sm text-muted">Nothing to review. New lessons appear here after calls.</p>}
      <Disclosure summary="Recent call analyses" badge={runs?.length || undefined}>
        {runs === null ? <p className="text-sm text-subtle">Not available yet.</p> : runs.length === 0 ? <p className="text-sm text-muted">No calls have been analysed yet.</p> : (
          <ul className="divide-y divide-border text-sm">
            {runs.map((r) => (
              <li key={r.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2">
                <Link to={`/history/${encodeURIComponent(r.call_id)}?tab=learning`} className="font-medium text-text underline-offset-2 hover:underline">{r.lead_name ?? r.call_id}</Link>
                <span className="text-xs text-subtle">{formatTime(Date.parse(r.at) / 1000)}</span>
                {r.status === "error" ? <StatusPill tone="danger" className="normal-case">Failed</StatusPill> : <span className="tabular text-muted">{r.suggestions} suggestion{r.suggestions === 1 ? "" : "s"}</span>}
                <span className="tabular ml-auto text-xs text-subtle">{formatInr(r.cost_inr)}</span>
                {r.error && <p className="w-full text-xs text-danger-fg">{r.error}</p>}
              </li>
            ))}
          </ul>
        )}
      </Disclosure>
    </div>
  );

  const right = current && lib ? (
    <div className="space-y-3">
      <button type="button" onClick={() => setCurrentId(null)} className="inline-flex items-center gap-1.5 text-sm font-medium text-accent hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring lg:hidden"><ArrowLeft className="h-4 w-4" aria-hidden />All items</button>
      <div className="rounded-card border border-border bg-surface p-4 md:p-5">
        <ErrorBoundary key={current.id} compact label="This item">
          {kindOf(current) === "answer"
            ? <AnswerCard api={api} entry={current} onSaved={decided} onChanged={(x) => library.upsert(x)} />
            : <TeachCard api={api} entry={current} groups={groups} onSkip={() => skip(current.id)} onSaved={decided} onAnswerSaved={(a) => { library.upsert(a); setToast({ entry: a, text: "Proposed answer added to the list" }); }} onEntryChanged={(x) => library.upsert(x)} onMerged={(label) => setToast({ text: `Already known: the bot already recognises this as ${label}` })} />}
        </ErrorBoundary>
      </div>
    </div>
  ) : null;

  return (
    <>
      <MasterDetail
        header={header}
        list={left}
        detail={right}
        selected={!!current}
        listWidth={420}
        empty={
          <div className="flex h-full min-h-[320px] flex-col items-center justify-center rounded-card border border-dashed border-border bg-surface px-6 py-16 text-center">
            <Inbox className="mb-3 h-7 w-7 text-subtle" aria-hidden />
            <p className="text-sm font-medium">{inbox.length === 0 ? "Nothing to review" : visible.length === 0 ? "Nothing matches the filters" : "Select an item"}</p>
            <p className="mt-1 max-w-md text-sm text-muted"><span className="font-medium text-text">Lesson</span>: the bot will RECOGNISE what customers mean. <span className="font-medium text-text">Proposed answer</span>: the bot will SAY it, once you approve it. Wording you write is saved as a proposed answer.</p>
          </div>
        }
      />
      {toastView}
    </>
  );
}

function Chips<T extends string>({ label, value, onChange, options }: { label: string; value: T; onChange: (v: T) => void; options: readonly (readonly [T, string])[] }) {
  return (
    <div role="group" aria-label={label} className="flex flex-wrap items-center gap-1">
      <span className="mr-1 w-9 text-xs text-subtle">{label}</span>
      {options.map(([v, text]) => (
        <button key={v} type="button" aria-pressed={value === v} onClick={() => onChange(v)} className={cn("rounded-pill border px-2.5 py-0.5 text-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring", value === v ? "border-accent bg-accent-soft font-medium text-accent" : "border-border bg-surface text-muted hover:text-text")}>{text}</button>
      ))}
    </div>
  );
}
