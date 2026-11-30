import { Card, StatusPill } from "@/design-system";
import type { HcRecord } from "@/lib/humanCalls";
import { formatInr } from "../objections/model";
import { formatDuration } from "../history/model";
import { humanOutcome } from "./model";

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return <div title={hint}><div className="tabular text-xl font-semibold leading-tight">{value}</div><div className="text-xs text-subtle">{label}</div></div>;
}

// How the call went: its outcome, the steps the caller took, and what reading it cost.
export function HumanSummaryTab({ rec }: { rec: HcRecord }) {
  const a = rec.analysis;
  const out = a ? humanOutcome(a.outcome) : null;
  const handled = a ? a.objections.filter((o) => o.outcome_after === "recovered").length : 0;
  return (
    <div className="space-y-4">
      <Card className="space-y-3">
        <div className="flex flex-wrap items-center gap-3">
          <h3 className="text-xs font-medium uppercase tracking-wide text-subtle">Outcome</h3>
          {out ? <StatusPill tone={out.tone} className="normal-case">{out.label}</StatusPill> : <span className="text-sm text-muted">Not known yet</span>}
        </div>
        {a ? (
          <>
            <h3 className="text-xs font-medium uppercase tracking-wide text-subtle">How the call went</h3>
            <ol className="list-decimal space-y-1 pl-5 text-sm text-text marker:text-subtle">{a.flow.map((s, i) => <li key={i}>{s}</li>)}</ol>
          </>
        ) : <p className="text-sm text-muted">{rec.status === "failed" ? "This call could not be read." : "The summary appears once the call has been read."}</p>}
      </Card>
      <Card>
        <div className="grid grid-cols-2 gap-x-6 gap-y-4 sm:grid-cols-3 lg:grid-cols-5">
          <Stat label="Length" value={formatDuration(rec.duration_s != null ? Math.round(rec.duration_s) : null)} />
          <Stat label="Turns" value={`${rec.turns?.length ?? 0}`} />
          <Stat label="Objections" value={a ? `${a.objections.length}` : "—"} hint={a ? `${handled} of them the customer carried on after` : undefined} />
          <Stat label="Questions" value={a ? `${a.questions.length}` : "—"} />
          <Stat label="Lessons" value={`${rec.suggestions?.length ?? 0}`} />
        </div>
      </Card>
      <Card className="space-y-3">
        <h3 className="text-xs font-medium uppercase tracking-wide text-subtle">What it cost</h3>
        {rec.cost ? (
          <div className="grid grid-cols-3 gap-x-6">
            <Stat label="Speech to text" value={formatInr(rec.cost.stt_inr)} />
            <Stat label="AI review" value={formatInr(rec.cost.analysis_inr)} />
            <Stat label="Total" value={formatInr(rec.cost.total_inr)} />
          </div>
        ) : <p className="text-sm text-muted">{rec.estimate_inr != null ? `Estimated ≈ ${formatInr(rec.estimate_inr)} before it ran; the real cost appears when it finishes.` : "Not known yet."}</p>}
      </Card>
    </div>
  );
}
