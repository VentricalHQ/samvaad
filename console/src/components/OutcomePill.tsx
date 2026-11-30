import { StatusPill } from "@/design-system";
import { cn } from "@/lib/cn";
import { outcomeLabel, outcomeTone } from "@/lib/format";

// Qualified green, Not qualified red, Callback amber, Handover purple (the accent), DNC grey.
export function OutcomePill({ outcome, large }: { outcome: string | null; large?: boolean }) {
  const size = large ? "px-3 py-1 text-sm" : "";
  if (outcome === "handover") {
    return <StatusPill tone="neutral" className={cn("normal-case bg-accent-soft text-accent", size)}>{outcomeLabel(outcome)}</StatusPill>;
  }
  const tone = outcome === "do_not_call" ? "neutral" : outcomeTone(outcome);
  return <StatusPill tone={tone} className={cn("normal-case", size)}>{outcomeLabel(outcome)}</StatusPill>;
}
