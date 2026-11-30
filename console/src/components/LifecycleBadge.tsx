import { StatusPill } from "@/design-system";
import { cn } from "@/lib/cn";
import { lifecycleOf } from "@/features/models/model";

// stable is green, candidate amber, experimental and draft grey, deprecated muted. Anything else shows nothing.
export function LifecycleBadge({ status }: { status: string | null | undefined }) {
  const l = lifecycleOf(status);
  if (!l) return null;
  return <StatusPill tone={l.tone} className={cn("normal-case", l.muted && "line-through opacity-60")}>{l.label}</StatusPill>;
}
