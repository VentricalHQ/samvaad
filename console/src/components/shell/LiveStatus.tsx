import { scriptFamilyName } from "@/lib/versions";
import { Cpu, Mic } from "lucide-react";
import { StatusPill, type Tone } from "@/design-system";
import { LifecycleBadge } from "@/components/LifecycleBadge";
import { useCall } from "@/features/call/CallProvider";
import type { CallStatus } from "@/features/call/callState";
import { voiceLabel } from "@/lib/format";
import { PipelinePill } from "./PipelinePill";
import { useLive } from "./useLive";

const STATE: Record<CallStatus, { label: string; tone: Tone }> = {
  idle: { label: "Ready", tone: "success" },
  on_call: { label: "On a call", tone: "warning" },
  handover: { label: "Handover", tone: "info" },
  ended: { label: "Call ended", tone: "neutral" },
};
const MODE = { bridge: "Phone line", local: "Local audio", browser: "Browser audio" } as const;

// The live state of the whole system in one row: is a call on, which script and Samvaad version new calls use, how audio is wired.
// `compact` is for narrow spaces (only the call state and the versions).
export function LiveStatus({ compact }: { compact?: boolean }) {
  const { status, health, connected } = useCall();
  const live = useLive();
  const s = STATE[status];
  return (
    <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5" aria-label="Live status">
      {!connected ? <StatusPill tone="danger" className="normal-case">Server offline</StatusPill> : <StatusPill tone={s.tone} size="dot" className="normal-case">{s.label}</StatusPill>}
      {health?.replay && <StatusPill tone="info" className="normal-case">Replay</StatusPill>}
      {live.script && <span className="inline-flex items-center gap-1.5 rounded-pill border border-border bg-surface px-2.5 py-1 text-xs" title="The script new calls use"><span className="text-muted">{scriptFamilyName(live.scriptFamily) ?? "Script"}</span><span className="tabular font-medium">{live.script}</span><LifecycleBadge status={live.scriptStatus} /></span>}
      {live.samvad && <span className="inline-flex items-center gap-1.5 rounded-pill border border-border bg-surface px-2.5 py-1 text-xs" title="The Samvaad version new calls use"><Cpu className="h-3.5 w-3.5 text-muted" aria-hidden /><span className="text-muted">Samvaad</span><span className="tabular font-medium">{live.samvad}</span><LifecycleBadge status={live.samvadStatus} /></span>}
      <PipelinePill />
      {!compact && health && <span className="inline-flex items-center gap-1.5 text-xs text-muted" title={health.mode === "browser" ? "Voice" : "Input → output, voice"}><Mic className="h-3.5 w-3.5" aria-hidden />{MODE[health.mode]} · {voiceLabel(health.voice)}</span>}
    </div>
  );
}
