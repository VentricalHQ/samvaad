import { OutcomePill } from "@/components/OutcomePill";
import type { Outcome } from "@/lib/types";

// Outcome pill, sub-outcome, lead score bar and the AI summary. Shared by the live summary card and
// the history drawer.
export function OutcomeBody({ o }: { o: Outcome }) {
  return (
    <div className="space-y-2 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <OutcomePill outcome={o.outcome} />
        {o.sub_outcome && <span className="text-muted">{o.sub_outcome}</span>}
      </div>
      {o.lead_score != null && (
        <div>
          <div className="flex items-baseline gap-1">
            <span className="tabular text-2xl font-semibold">{o.lead_score}</span>
            <span className="text-xs text-subtle">/ 100 lead score</span>
          </div>
          <div className="mt-1 h-1.5 overflow-hidden rounded-pill bg-surface-2">
            <div className="h-full bg-accent" style={{ width: `${Math.min(100, Math.max(0, o.lead_score))}%` }} />
          </div>
        </div>
      )}
      {o.summary && <p className="text-muted">{o.summary}</p>}
    </div>
  );
}
