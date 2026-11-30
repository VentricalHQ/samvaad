import { useMemo, useState, type ReactNode } from "react";
import { Check } from "lucide-react";
import { useAudio } from "@/audio/AudioProvider";
import { Conversation } from "@/components/Conversation";
import { PageContainer } from "@/components/PageContainer";
import { Card } from "@/design-system";
import { cn } from "@/lib/cn";
import { judgements } from "@/lib/judgement";
import { formatCallback } from "@/lib/format";
import { useNow } from "@/lib/useNow";
import { CallAlerts } from "./CallAlerts";
import { CallBar } from "./CallBar";
import { useCall } from "./CallProvider";
import { currentStage, latencyOf } from "./callState";
import { HealthPanel, StageStepper, SummaryCard } from "./HealthPanel";
import { LeadPanel } from "./LeadPanel";
import { StartingPanel, useStarting } from "./StartingPanel";

function Step({ n, done, children }: { n: number; done: boolean; children: string }) {
  return (
    <li className="flex items-center gap-3 text-sm">
      <span className={cn(
        "flex h-6 w-6 shrink-0 items-center justify-center rounded-full border text-xs font-semibold",
        done ? "border-success-fg bg-success-bg text-success-fg" : "border-border text-subtle",
      )}>
        {done ? <Check className="h-3.5 w-3.5" aria-label="done" /> : n}
      </span>
      <span className={done ? "text-muted" : "text-text"}>{children}</span>
    </li>
  );
}

// Shown before a call: three steps instead of an empty box.
function ReadyChecklist({ audioOk, hasName }: { audioOk: boolean; hasName: boolean }) {
  return (
    <div className="flex h-full flex-col items-center justify-center px-4 text-center">
      <p className="mb-4 text-md font-semibold">Ready to call</p>
      <ol className="space-y-3 text-left">
        <Step n={1} done={audioOk}>Connect audio</Step>
        <Step n={2} done={hasName}>Enter the lead's name</Step>
        <Step n={3} done={false}>Press Call</Step>
      </ol>
      <p className="mt-4 max-w-xs text-xs text-subtle">The conversation appears here as it happens.</p>
    </div>
  );
}

export function CallPage() {
  const { state, status, health, stageOrder, optionalStages } = useCall();
  const audio = useAudio();
  const [name, setName] = useState("");
  const live = status === "on_call" || status === "handover";
  const nowMs = useNow(live);
  const persona = health?.agent_name ?? "";
  const hasHub = health != null && health.audio_connected !== null;
  const audioOk = !hasHub || audio.state === "connected";
  const stage = live ? currentStage(state.stages, stageOrder, optionalStages) : null;
  // The resolved callback arrives with the outcome; the raw record fields may carry it earlier.
  const f = state.fields;
  const callback = formatCallback(
    state.outcome?.callback_label ?? (typeof f.callback_label === "string" ? f.callback_label : null),
    state.outcome?.callback_at ?? (typeof f.callback_at === "string" ? f.callback_at : null),
  );
  const judged = useMemo(() => judgements(state.turns), [state.turns]);
  const noTurns = state.turns.length === 0 && !state.partial;
  const starting = useStarting() && status !== "ended" && !state.turns.some((t) => t.speaker === "bot");

  return (
    // Desktop (lg+): the page is locked to the viewport; the call bar stays put and each column scrolls
    // on its own. Phone: normal stacked page scroll, no nested scroll areas.
    <div className="flex flex-1 flex-col lg:min-h-0">
      <CallBar name={name} setName={setName} />
      <PageContainer className="flex w-full flex-col gap-4 lg:min-h-0 lg:flex-1 lg:overflow-hidden lg:py-4">
        <CallAlerts state={state} />
        <div className="grid gap-4 lg:min-h-0 lg:flex-1 lg:grid-cols-[280px_minmax(0,1fr)_300px] lg:grid-rows-[minmax(0,1fr)]">
          <Column title="Lead">
            <LeadPanel name={status === "idle" ? (name.trim() || null) : state.leadName} fields={state.fields} flags={state.flags} stage={stage} callback={callback} optionalStages={optionalStages} />
          </Column>

          <Column title="Conversation" scroller aside={state.leadName && status !== "idle" ? <span className="text-sm text-muted">{state.leadName}</span> : null}>
            <Card className="flex min-h-[320px] shrink-0 grow flex-col px-5 py-4">
              {starting ? (
                <StartingPanel audioOk={audioOk} />
              ) : status === "idle" ? (
                <ReadyChecklist audioOk={audioOk} hasName={name.trim().length > 0} />
              ) : noTurns ? (
                <p className="py-10 text-center text-sm text-subtle">{state.ended ? "No turns were recorded." : "Waiting for the first turn…"}</p>
              ) : (
                <Conversation turns={state.turns} partial={state.partial} latencyOf={(t) => latencyOf(state, t)} follow persona={persona} judgements={judged} />
              )}
            </Card>
          </Column>

          <Column title="Call health">
            <div className="space-y-4">
              {state.ended && <SummaryCard state={state} />}
              <HealthPanel state={state} nowMs={nowMs} />
              {status !== "idle" && <StageStepper state={state} current={stage} order={stageOrder} optional={optionalStages} />}
            </div>
          </Column>
        </div>
      </PageContainer>
    </div>
  );
}

// One body column. On desktop it is its own scroll container with a sticky title; `scroller` marks
// the conversation column, whose scroll position drives auto-scroll.
function Column({ title, aside, scroller, children }: { title: string; aside?: ReactNode; scroller?: boolean; children: ReactNode }) {
  return (
    <section
      data-scroll={scroller ? "" : undefined}
      className="flex min-w-0 flex-col lg:-mx-1 lg:min-h-0 lg:overflow-y-auto lg:overscroll-contain lg:px-1"
    >
      <header className="sticky top-0 z-20 flex shrink-0 items-center justify-between bg-bg pb-2 pt-0.5">
        <h2 className="text-xs font-medium uppercase tracking-wide text-subtle">{title}</h2>
        {aside}
      </header>
      {children}
    </section>
  );
}
