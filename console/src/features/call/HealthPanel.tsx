import { useEffect, useRef, useState } from "react";
import { Check, Circle, Loader2, Minus, X } from "lucide-react";
import { Card } from "@/design-system";
import { OutcomeBody } from "./OutcomeBody";
import { api } from "@/lib/api";
import { cn } from "@/lib/cn";
import { humanize, sentimentDot } from "@/lib/format";
import { samvadShare, shareHint, shareText } from "@/lib/judgement";
import { writerTotal, writerUsed } from "@/lib/writer";
import type { StageStatus } from "@/lib/types";
import { optionalStageValue } from "./qualify";
import { aiTurnCounts, callSeconds, latencyOf, latencyStats, reachedStages, type CallState } from "./callState";

const STT_INR_PER_SECOND = 0.49 / 60; // Sarvam STT pricing used in the plan

function Heading({ children }: { children: string }) {
  return <h3 className="mb-2 text-xs font-medium uppercase tracking-wide text-subtle">{children}</h3>;
}

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div title={hint}>
      <div className="tabular text-lg font-semibold leading-tight">{value}</div>
      <div className="text-xs text-subtle">{label}</div>
    </div>
  );
}

export function LatencySparkline({ values }: { values: number[] }) {
  if (values.length === 0) return <div className="h-7 text-xs text-subtle">No replies yet</div>;
  const max = Math.max(...values, 1);
  const w = 120, h = 28;
  const pts = values.map((v, i) => [values.length === 1 ? w / 2 : (i / (values.length - 1)) * w, h - 3 - (v / max) * (h - 6)]);
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="h-7 w-full text-accent" role="img" aria-label={`Latency per reply, ${values.join(", ")} milliseconds`} preserveAspectRatio="none">
      {values.length > 1 && <polyline points={pts.map((p) => p.join(",")).join(" ")} fill="none" stroke="currentColor" strokeWidth="1.5" vectorEffect="non-scaling-stroke" />}
      {pts.map(([x, y], i) => <circle key={i} cx={x} cy={y} r="2" fill="currentColor" vectorEffect="non-scaling-stroke" />)}
    </svg>
  );
}

// Right column: latency, cost, interruptions and the sentiment trend.
export function HealthPanel({ state, nowMs }: { state: CallState; nowMs: number }) {
  const turns = state.turns.filter(Boolean);
  const lat = latencyStats(state);
  const perTurn = turns.filter((t) => t.speaker === "bot").map((t) => latencyOf(state, t)).filter((v): v is number => v != null);
  const interruptions = turns.filter((t) => t.interrupted).length;
  const sentiments = turns.filter((t) => t.speaker === "customer" && t.sentiment).map((t) => t.sentiment as string);
  // Only the final cost is exact. While live we show the speech-to-text part, which is known from the clock.
  const ai = aiTurnCounts(state);
  const share = samvadShare(turns);
  const wrote = writerUsed(turns);
  const live = !state.ended;
  const cost = state.outcome && state.ended ? state.outcome.cost_inr : callSeconds(state, nowMs) * STT_INR_PER_SECOND;
  return (
    <Card className="space-y-4">
      <div>
        <div className="grid grid-cols-2 gap-3">
          <Stat label="Avg latency" value={lat ? `${lat.avg} ms` : "—"} />
          <Stat label="Max latency" value={lat ? `${lat.max} ms` : "—"} />
          {writerTotal(wrote) > 0 && <Stat label="Samvaad wrote" value={`${wrote.samvad} of ${writerTotal(wrote)}`} hint={`Sarvam backup wrote ${wrote.sarvam}; the approved line was said ${wrote.script} time(s)`} />}
          {share.choices > 0 && <Stat label="Samvaad decided" value={shareText(share)} hint={shareHint(share)} />}
        </div>
        <div className="mt-2"><LatencySparkline values={perTurn} /></div>
      </div>
      <div className="grid grid-cols-2 gap-3">
        <Stat
          label={live ? "Cost so far (STT)" : "Cost"}
          value={`${live ? "≈ " : ""}₹${cost.toFixed(2)}`}
          hint={live ? "Speech-to-text only, from the call clock. The full cost (speech, replies, AI) appears when the call ends." : "Final estimated cost"}
        />
        <Stat label="Interruptions" value={String(interruptions)} />
      </div>
      {(state.mode === "natural" || ai.generated + ai.fallback > 0) && (
        <p className="text-sm text-muted" title="Natural mode: bot lines worded live by the AI, and lines that fell back to the script">
          AI-written turns: <span className="tabular font-medium text-text">{ai.generated}</span> · fallbacks: <span className="tabular font-medium text-text">{ai.fallback}</span>
        </p>
      )}
      <div>
        <Heading>Sentiment</Heading>
        {sentiments.length === 0 ? (
          <p className="text-xs text-subtle">Appears as the customer speaks</p>
        ) : (
          <div className="flex flex-wrap gap-1.5" aria-label="Customer sentiment over the call">
            {sentiments.map((s, i) => (
              <span key={i} title={s} className={cn("h-2.5 w-2.5 rounded-full", sentimentDot(s))} />
            ))}
          </div>
        )}
      </div>
    </Card>
  );
}

function StageIcon({ status, active }: { status: StageStatus; active: boolean }) {
  if (status === "passed") return <Check className="h-3.5 w-3.5 text-success-fg" aria-label="passed" />;
  if (status === "failed") return <X className="h-3.5 w-3.5 text-danger-fg" aria-label="failed" />;
  if (status === "skipped") return <Minus className="h-3.5 w-3.5 text-subtle" aria-label="skipped" />;
  return active ? <Loader2 className="h-3.5 w-3.5 animate-spin text-accent" aria-label="current" /> : <Circle className="h-3.5 w-3.5 text-subtle" aria-label="next" />;
}

// Compact vertical stepper: the stages the call has reached, plus the next required one. Optional stages
// (captured only if the customer mentions them) are muted: the value if captured, "—" if not.
export function StageStepper({ state, current, order, optional }: { state: CallState; current: string | null; order: readonly string[]; optional: readonly string[] }) {
  const captured = (stage: string) => optionalStageValue(stage, state.fields) !== null;
  const rows = reachedStages(state.stages, order, optional, captured);
  return (
    <Card>
      <Heading>Stages</Heading>
      <ol className="relative space-y-2">
        {rows.map(({ stage, status, optional: isOptional }, i) => {
          const active = !isOptional && stage === current;
          const upcoming = !isOptional && status === "pending" && !active;
          const value = isOptional ? optionalStageValue(stage, state.fields) : null;
          return (
            <li key={stage} className={cn("relative flex items-center gap-2.5 text-sm", isOptional && "text-muted")}>
              {i < rows.length - 1 && <span aria-hidden className="absolute left-[6.5px] top-4 h-[calc(100%+0.25rem)] w-px bg-border" />}
              <span className="relative z-10 flex h-3.5 w-3.5 items-center justify-center bg-surface">
                {isOptional
                  ? (value ? <Check className="h-3.5 w-3.5 text-success-fg" aria-label="captured" /> : <Minus className="h-3.5 w-3.5 text-subtle" aria-label="not mentioned" />)
                  : <StageIcon status={status} active={active} />}
              </span>
              <span className={cn(active && "font-medium", upcoming && "text-subtle")}>{humanize(stage)}</span>
              {upcoming && <span className="text-xs text-subtle">next</span>}
              {isOptional && (
                <>
                  <span className="rounded-pill bg-surface-2 px-1.5 py-px text-[11px] text-subtle">optional</span>
                  <span className={cn("ml-auto min-w-0 truncate text-right text-xs", value ? "text-text" : "text-subtle")}>{value ?? "—"}</span>
                </>
              )}
            </li>
          );
        })}
      </ol>
    </Card>
  );
}

// Ended: what the call was about, the score and the recording.
export function SummaryCard({ state }: { state: CallState }) {
  const [noAudio, setNoAudio] = useState(false);
  const last = useRef<string | null>(null);
  useEffect(() => {
    if (last.current !== state.callId) { last.current = state.callId; setNoAudio(false); }
  }, [state.callId]);
  return (
    <Card className="space-y-3">
      <h2 className="text-xs font-medium uppercase tracking-wide text-subtle">Call summary</h2>
      {state.outcome ? <OutcomeBody o={state.outcome} /> : <p className="text-sm text-subtle">Saving the call…</p>}
      {state.outcome && !state.outcome.summary && <p className="text-sm text-subtle">No AI summary for this call.</p>}
      {state.callId && (
        <div>
          <Heading>Recording</Heading>
          {noAudio ? (
            <p className="text-sm text-subtle">No recording saved for this call.</p>
          ) : (
            <audio key={state.callId} controls preload="metadata" className="w-full" src={api.recordingUrl(state.callId)} onError={() => setNoAudio(true)} />
          )}
        </div>
      )}
    </Card>
  );
}
