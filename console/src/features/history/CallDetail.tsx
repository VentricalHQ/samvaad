import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ArrowLeft, Check, Link2 } from "lucide-react";
import { ModePill } from "@/components/ModePill";
import { OutcomePill } from "@/components/OutcomePill";
import { Button, Card, ErrorState, Skeleton } from "@/design-system";
import { api } from "@/lib/api";
import { cn } from "@/lib/cn";
import { formatCallback, formatTime } from "@/lib/format";
import { formatInr } from "@/features/objections/model";
import { VersionChips } from "@/components/VersionChips";
import { callVersions } from "@/lib/versions";
import type { SavedCall } from "@/lib/types";
import { ConversationTab } from "./ConversationTab";
import { LeadTab } from "./LeadTab";
import { LearningTab } from "./LearningTab";
import { durationSeconds, formatDuration, turnOffsets } from "./model";
import { SamvadReview } from "./SamvadReview";
import { CorrectionDrawer, type CorrectionTarget } from "./CorrectionDrawer";
import { getCorrectionsApi } from "@/lib/samvadCorrections";
import type { Judgement } from "@/lib/judgement";
import type { Turn } from "@/lib/types";
import { ReanalyzeButton } from "./ReanalyzeButton";
import { SummaryTab } from "./SummaryTab";

const TABS = [
  { id: "conversation", label: "Conversation" },
  { id: "lead", label: "Lead" },
  { id: "learning", label: "Learning" },
  { id: "samvad", label: "Samvaad's review" },
  { id: "summary", label: "Summary and timings" },
] as const;
type TabId = (typeof TABS)[number]["id"];

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-[11px] font-medium uppercase tracking-wide text-subtle">{label}</dt>
      <dd className="mt-0.5 text-sm text-text">{children}</dd>
    </div>
  );
}

// The right-hand pane: who the call was with and how it went, then four tabs. The header and tabs stay put and
// the tab contents scroll (on a phone it is one normal page, with a way back to the list).
export function CallDetail({ id }: { id: string }) {
  const [params, setParams] = useSearchParams();
  const [call, setCall] = useState<SavedCall | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [copied, setCopied] = useState(false);
  const [learnKey, setLearnKey] = useState(0); // bumped after a re-analysis so the Learning tab reloads

  useEffect(() => {
    let live = true;
    setCall(null);
    setError(null);
    api.call(id).then((c) => live && setCall(c), (e) => live && setError(e));
    return () => { live = false; };
  }, [id]);

  const turnParam = params.get("turn");
  const turn = turnParam !== null && /^\d+$/.test(turnParam) ? Number(turnParam) : null;
  const tabParam = params.get("tab");
  // A link that names a turn lands on the conversation.
  const tab: TabId = TABS.some((t) => t.id === tabParam) ? (tabParam as TabId) : "conversation";
  const setTab = (t: TabId) => { const p = new URLSearchParams(params); p.set("tab", t); if (t !== "conversation") p.delete("turn"); setParams(p, { replace: true }); };

  const corrections = useMemo(getCorrectionsApi, []);
  const [fixing, setFixing] = useState<CorrectionTarget | null>(null);
  const [saved, setSaved] = useState(false);
  const correct = (t: Turn, j: Judgement | null) => {
    if (j) { const top = j.chooser.ranked[0]?.id ?? null; const cands = j.chooser.candidates ?? j.chooser.ranked.map((r) => r.id); setFixing({ kind: "move", turnIndex: t.index, botLine: t.line_id, samvadLine: top, candidates: [...new Set([...(t.line_id ? [t.line_id] : []), ...cands])] }); }
    else setFixing({ kind: "intent", turnIndex: t.index, samvadLabel: t.shadow?.label ?? null, text: t.text });
  };

  const copy = async () => {
    try { await navigator.clipboard.writeText(window.location.href); setCopied(true); setTimeout(() => setCopied(false), 2000); } catch { /* clipboard blocked */ }
  };

  const back = (
    <Link to="/history" className="mb-3 inline-flex items-center gap-1.5 text-sm font-medium text-accent hover:underline lg:hidden">
      <ArrowLeft className="h-4 w-4" aria-hidden />All calls
    </Link>
  );

  if (error) return <div>{back}<ErrorState error={error} /></div>;
  if (!call) {
    return (
      <div aria-busy="true" aria-label="Loading the call">
        {back}
        <Card className="space-y-3"><Skeleton className="h-6 w-56" /><Skeleton className="h-4 w-80 max-w-full" /><Skeleton className="h-5 w-40" /></Card>
        <Skeleton className="mt-4 h-64 w-full" />
      </div>
    );
  }

  const dur = durationSeconds(call.started_at, call.ended_at);
  const ran = callVersions(call);
  const callback = formatCallback(call.callback_label, call.callback_at);
  const slot = typeof call.fields.slot === "number" ? ({ 1: "9:30 to 11:30 AM", 2: "12:30 to 2:30 PM", 3: "4 to 6 PM" } as Record<number, string>)[call.fields.slot] : null;

  return (
    <div className="flex min-h-0 flex-col lg:h-full lg:overflow-y-auto">
      {back}
      <Card className="shrink-0 space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <h2 className="truncate text-lg font-semibold">{call.lead_name}</h2>
            <p className="text-sm text-muted">
              <span className="tabular">{formatTime(call.started_at)}</span>
              <span aria-hidden> · </span>
              <span className="tabular" title="Call duration">{formatDuration(dur)}</span>
              <span aria-hidden> · </span>
              <span className="select-all text-xs text-subtle" title="Call id">{call.call_id}</span>
            </p>
            <p className="mt-1.5"><VersionChips script={ran.script?.version ?? null} family={ran.script?.family} hash={ran.script?.hash} model={ran.model} bundle={call.models?.bundle} writer={call.models?.writer_version ?? call.models?.writer} listener={call.models?.suno} dashes title="What this call ran with" /></p>
          </div>
          <div className="flex flex-wrap items-start gap-3">
            <ReanalyzeButton callId={call.call_id} onDone={() => setLearnKey((k) => k + 1)} />
            <Button size="sm" variant="secondary" onClick={() => void copy()}>
              {copied ? <><Check className="h-3.5 w-3.5" />Copied</> : <><Link2 className="h-3.5 w-3.5" />Copy link</>}
            </Button>
          </div>
        </div>
        <dl className={cn("grid grid-cols-2 gap-x-6 gap-y-3 sm:grid-cols-3 xl:grid-cols-6", tab === "conversation" && "lg:[@media(max-height:760px)]:hidden")}>
          <Fact label="Outcome"><div className="flex flex-wrap items-center gap-1.5"><OutcomePill outcome={call.outcome} />{call.sub_outcome && <span className="text-xs text-muted">{call.sub_outcome}</span>}</div></Fact>
          <Fact label="Lead score"><span className="tabular font-semibold">{call.lead_score ?? "—"}</span>{call.lead_score != null && <span className="text-xs text-subtle"> / 100</span>}</Fact>
          <Fact label="Mode">{call.mode ? <ModePill mode={call.mode} /> : "—"}</Fact>
          <Fact label="Cost"><span className="tabular">{formatInr(call.cost_inr)}</span></Fact>
          <Fact label="Callback">{callback ?? <span className="text-subtle">—</span>}</Fact>
          <Fact label="Visit slot">{slot ?? (call.fields.slot_none_suits === true ? "None suited" : <span className="text-subtle">—</span>)}</Fact>
        </dl>
      </Card>

      <div role="tablist" aria-label="Call details" className="mt-4 flex shrink-0 gap-1 overflow-x-auto border-b border-border">
        {TABS.map((t) => (
          <button
            key={t.id}
            role="tab"
            type="button"
            id={`call-tab-${t.id}`}
            aria-selected={tab === t.id}
            aria-controls="call-panel"
            onClick={() => setTab(t.id)}
            className={cn(
              "-mb-px shrink-0 border-b-2 px-3 py-2 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
              tab === t.id ? "border-accent font-medium text-accent" : "border-transparent text-muted hover:text-text",
            )}
          >
            {t.label}
          </button>
        ))}
      </div>

      {saved && <p role="status" className="mt-2 rounded-input border border-success-fg/30 bg-success-bg px-3 py-1.5 text-sm text-success-fg">Saved for review. It trains Samvaad only once someone approves it in Review.</p>}
      <CorrectionDrawer api={corrections} callId={call.call_id} target={fixing} onClose={() => setFixing(null)} onSaved={() => { setFixing(null); setSaved(true); setTimeout(() => setSaved(false), 6000); }} />
      <div id="call-panel" role="tabpanel" aria-labelledby={`call-tab-${tab}`} className={cn("flex min-h-0 flex-1 flex-col pt-4", tab === "conversation" ? "lg:min-h-[300px] lg:overflow-hidden" : "lg:overflow-y-auto lg:px-1 lg:pb-2")}>
        {tab === "conversation" && (
          <ConversationTab
            turns={call.turns.map((t, i) => ({ ...t, index: i }))}
            offsets={turnOffsets(call.turns, call.started_at)}
            audioUrl={api.recordingUrl(call.call_id)}
            callKey={call.call_id}
            turn={turn}
            persona={call.agent_name ?? undefined}
            onCorrect={correct}
          />
        )}
        {tab === "lead" && <LeadTab call={call} />}
        {tab === "learning" && <LearningTab key={learnKey} call={call} />}
        {tab === "samvad" && <SamvadReview call={call} onOpenTurn={(i) => { const p = new URLSearchParams(params); p.set("tab", "conversation"); p.set("turn", String(i)); setParams(p, { replace: true }); }} />}
        {tab === "summary" && <SummaryTab call={call} />}
      </div>
    </div>
  );
}
