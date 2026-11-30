import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { ArrowLeft, Check, Link2 } from "lucide-react";
import { DeleteInline } from "@/components/DeleteInline";
import { Button, Card, ErrorState, Skeleton, StatusPill } from "@/design-system";
import { useCall } from "@/features/call/CallProvider";
import { cn } from "@/lib/cn";
import { formatTime } from "@/lib/format";
import { getHumanCallsApi } from "@/lib/humanCallsApi";
import type { HcRecord } from "@/lib/humanCalls";
import { ConversationTab } from "../history/ConversationTab";
import { formatDuration } from "../history/model";
import { formatInr } from "../objections/model";
import { HumanLearningTab } from "./HumanLearningTab";
import { HumanSummaryTab } from "./HumanSummaryTab";
import { HumanVsBotTab } from "./HumanVsBotTab";
import { humanOutcome, isTerminal, mapTurns, offsetsOf, SPEAKER_LABEL, statusLabel, stripExt, toEpochSeconds } from "./model";

const TABS = [
  { id: "conversation", label: "Conversation" },
  { id: "learning", label: "Learning" },
  { id: "compare", label: "Human vs bot" },
  { id: "summary", label: "Summary" },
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

// An uploaded human call, with the same pane layout as a bot call: a header, then tabs. The transcript has the caller as
// "Agent (human)", the audio is synced to it, and a tab compares what the human said with what the bot would say.
export function HumanCallDetail({ id, onDeleted }: { id: string; onDeleted?: (id: string) => void }) {
  const api = useMemo(() => getHumanCallsApi(), []);
  const navigate = useNavigate();
  const { humanCalls } = useCall();
  const [params, setParams] = useSearchParams();
  const [rec, setRec] = useState<HcRecord | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [copied, setCopied] = useState(false);

  const load = useCallback(() => { api.get(id).then(setRec, setError); }, [api, id]);
  useEffect(() => { setRec(null); setError(null); load(); }, [id, load]);
  // Still being processed: follow it (an event reloads at once; polling covers a missed one).
  const running = rec ? !isTerminal(rec.status) : false;
  const evStatus = humanCalls[id]?.status;
  useEffect(() => { if (evStatus) load(); }, [evStatus, load]);
  useEffect(() => {
    if (!running) return;
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, [running, load]);

  const turnParam = params.get("turn");
  const turn = turnParam !== null && /^\d+$/.test(turnParam) ? Number(turnParam) : null;
  const tabParam = params.get("tab");
  const tab: TabId = TABS.some((t) => t.id === tabParam) ? (tabParam as TabId) : "conversation";
  const setTab = (t: TabId) => { const p = new URLSearchParams(params); p.set("tab", t); if (t !== "conversation") p.delete("turn"); setParams(p, { replace: true }); };
  const copy = async () => { try { await navigator.clipboard.writeText(window.location.href); setCopied(true); setTimeout(() => setCopied(false), 2000); } catch { /* clipboard blocked */ } };

  const back = <Link to="/history" className="mb-3 inline-flex items-center gap-1.5 text-sm font-medium text-accent hover:underline lg:hidden"><ArrowLeft className="h-4 w-4" aria-hidden />All calls</Link>;

  if (error) return <div>{back}<ErrorState error={error} /></div>;
  if (!rec) return <div aria-busy="true" aria-label="Loading the call">{back}<Card className="space-y-3"><Skeleton className="h-6 w-56" /><Skeleton className="h-4 w-80 max-w-full" /></Card><Skeleton className="mt-4 h-64 w-full" /></div>;

  const out = rec.analysis ? humanOutcome(rec.analysis.outcome) : null;
  const turns = rec.turns ?? [];

  return (
    <div className="flex min-h-0 flex-col lg:h-full">
      {back}
      <Card className="shrink-0 space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="truncate text-lg font-semibold">{stripExt(rec.filename)}</h2>
              <StatusPill tone="info" className="normal-case">Human</StatusPill>
              {!isTerminal(rec.status) && <StatusPill tone="warning" className="normal-case">{statusLabel(rec.status)}</StatusPill>}
            </div>
            <p className="text-sm text-muted">
              <span className="tabular">{formatTime(toEpochSeconds(rec.created_at))}</span><span aria-hidden> · </span>
              <span className="tabular" title="Length of the recording">{formatDuration(rec.duration_s != null ? Math.round(rec.duration_s) : null)}</span><span aria-hidden> · </span>
              <span className="select-all text-xs text-subtle" title="Call id">{rec.id}</span>
            </p>
          </div>
          <div className="flex flex-wrap items-start gap-3">
            <Button size="sm" variant="secondary" onClick={() => void copy()}>{copied ? <><Check className="h-3.5 w-3.5" />Copied</> : <><Link2 className="h-3.5 w-3.5" />Copy link</>}</Button>
            <DeleteInline label="Delete call" explain="Delete this recording and everything learned from it? Lessons still waiting for approval go too; ones you approved stay." onConfirm={async () => { await api.remove(rec.id); onDeleted?.(rec.id); navigate("/history"); }} />
          </div>
        </div>
        <dl className="grid grid-cols-2 gap-x-6 gap-y-3 sm:grid-cols-4">
          <Fact label="Outcome">{out ? <StatusPill tone={out.tone} className="normal-case">{out.label}</StatusPill> : <span className="text-subtle">—</span>}</Fact>
          <Fact label="Cost"><span className="tabular">{rec.cost ? formatInr(rec.cost.total_inr) : rec.estimate_inr != null ? `≈ ${formatInr(rec.estimate_inr)}` : "—"}</span></Fact>
          <Fact label="Lessons">{rec.suggestions ? `${rec.suggestions.length} suggested` : <span className="text-subtle">—</span>}</Fact>
          <Fact label="Turns"><span className="tabular">{turns.length || "—"}</span></Fact>
        </dl>
        {rec.status === "failed" && <p role="alert" className="text-sm text-danger-fg">This call failed{rec.error ? `: ${rec.error}` : "."}</p>}
      </Card>

      <div role="tablist" aria-label="Call details" className="mt-4 flex shrink-0 gap-1 overflow-x-auto border-b border-border">
        {TABS.map((t) => (
          <button key={t.id} role="tab" type="button" id={`hc-tab-${t.id}`} aria-selected={tab === t.id} aria-controls="hc-panel" onClick={() => setTab(t.id)}
            className={cn("-mb-px shrink-0 border-b-2 px-3 py-2 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring", tab === t.id ? "border-accent font-medium text-accent" : "border-transparent text-muted hover:text-text")}>
            {t.label}
          </button>
        ))}
      </div>

      <div id="hc-panel" role="tabpanel" aria-labelledby={`hc-tab-${tab}`} className="min-h-0 flex-1 pt-4 lg:overflow-y-auto lg:px-1 lg:pb-2">
        {tab === "conversation" && (
          turns.length === 0 ? <p className="py-8 text-center text-sm text-subtle">{running ? "The transcript appears once the call has been transcribed." : "No transcript was produced for this call."}</p> : (
            <ConversationTab turns={mapTurns(turns)} offsets={offsetsOf(turns)} audioUrl={api.audioUrl(rec.id)} callKey={rec.id} turn={turn} persona="H" speakerLabels={{ bot: SPEAKER_LABEL.agent, customer: SPEAKER_LABEL.customer }} />
          )
        )}
        {tab === "learning" && <HumanLearningTab rec={rec} />}
        {tab === "compare" && <HumanVsBotTab rec={rec} />}
        {tab === "summary" && <HumanSummaryTab rec={rec} />}
      </div>
    </div>
  );
}
