import { listenerNotice } from "@/lib/listener";
import { Card } from "@/design-system";
import { cn } from "@/lib/cn";
import { formatInr } from "@/features/objections/model";
import { samvadShare, shareHint, shareText } from "@/lib/judgement";
import { writerTotal, writerUsed } from "@/lib/writer";
import type { SavedCall } from "@/lib/types";
import { durationSeconds, formatDuration, timingStats } from "./model";
import { ScorecardCard } from "./ScorecardCard";

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div title={hint}>
      <div className="tabular text-xl font-semibold leading-tight">{value}</div>
      <div className="text-xs text-subtle">{label}</div>
    </div>
  );
}

const tone = (ms: number) => (ms <= 800 ? "bg-success-fg" : ms <= 1500 ? "bg-warning-fg" : "bg-danger-fg");

// The AI's summary of the call, how long the bot took to answer on each turn, and what it cost.
export function SummaryTab({ call }: { call: SavedCall }) {
  const timing = timingStats(call.turns);
  const bot = call.turns.filter((t) => t.speaker === "bot").length;
  const interrupted = call.turns.filter((t) => t.interrupted).length;
  const dur = durationSeconds(call.started_at, call.ended_at);
  const wrote = call.writer_used ?? writerUsed(call.turns); // the server's count when it sends one, else counted from the turns
  const share = call.samvad ?? samvadShare(call.turns); // the server's count when it sends one, else counted from the turns

  return (
    <div className="space-y-4">
      <Card className="space-y-2">
        <h3 className="text-xs font-medium uppercase tracking-wide text-subtle">Summary</h3>
        {call.summary ? <p className="max-w-prose text-sm text-text">{call.summary}</p> : <p className="text-sm text-muted">No AI summary was written for this call.</p>}
      </Card>

      {listenerNotice(call.listener) && <p role="status" className="rounded-card border border-warning-fg/30 bg-warning-bg px-4 py-2 text-sm text-warning-fg">{listenerNotice(call.listener)}</p>}

      <ScorecardCard callId={call.call_id} />

      <Card>
        <div className="grid grid-cols-2 gap-x-6 gap-y-4 sm:grid-cols-3 lg:grid-cols-6">
          <Stat label="Lead score" value={call.lead_score != null ? `${call.lead_score} / 100` : "—"} />
          <Stat label="Cost" value={formatInr(call.cost_inr)} hint="Estimated: speech, replies and AI for this call" />
          <Stat label="Duration" value={formatDuration(dur)} />
          <Stat label="Turns" value={`${call.turns.length}`} hint={`${bot} from the bot, ${call.turns.length - bot} from the customer`} />
          <Stat label="Interruptions" value={`${interrupted}`} />
          {writerTotal(wrote) > 0 && <Stat label="Samvaad wrote" value={`${wrote.samvad} of ${writerTotal(wrote)}`} hint={`Sarvam backup wrote ${wrote.sarvam}; the approved line was said ${wrote.script} time(s)${call.writer_cost_inr ? ` · writer cost ₹${call.writer_cost_inr.toFixed(2)}` : ""}`} />}
          {call.writer_cost_inr ? <Stat label="Writer cost" value={formatInr(call.writer_cost_inr)} hint="Sarvam only; Samvaad costs nothing" /> : null}
          {share.choices > 0 && <Stat label="Samvaad decided" value={shareText(share)} hint={shareHint(share)} />}
          {call.mode === "natural" && <Stat label="AI-written turns" value={`${call.generated_turns ?? 0} · ${call.fallback_turns ?? 0} fallback`} />}
        </div>
      </Card>

      <Card className="space-y-3">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h3 className="text-xs font-medium uppercase tracking-wide text-subtle">Reply timing</h3>
          {timing && <p className="tabular text-xs text-muted">average {timing.avg} ms · 90th percentile {timing.p90} ms · slowest {timing.max} ms</p>}
        </div>
        <p className="text-xs text-muted">How long after the customer stopped talking the bot began to answer, for each reply.</p>
        {!timing ? (
          <p className="text-sm text-muted">No timings were recorded for this call.</p>
        ) : (
          <ul className="space-y-2">
            {timing.perTurn.map((p) => (
              <li key={p.index} className="grid grid-cols-[2.5rem_minmax(0,1fr)_3.5rem] items-center gap-3 text-sm">
                <span className="tabular text-xs text-subtle" title="Turn number">#{p.index + 1}</span>
                <div className="min-w-0">
                  <p className="truncate text-xs text-muted" title={call.turns[p.index].text}>{call.turns[p.index].text}</p>
                  <div className="mt-1 h-1.5 overflow-hidden rounded-pill bg-surface-2" role="meter" aria-label={`Reply time ${p.ms} ms`} aria-valuemin={0} aria-valuemax={timing.max} aria-valuenow={p.ms}>
                    <div className={cn("h-full", tone(p.ms))} style={{ width: `${Math.max(3, Math.round((p.ms / timing.max) * 100))}%` }} />
                  </div>
                </div>
                <span className="tabular text-right text-xs text-text">{p.ms} ms</span>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}
