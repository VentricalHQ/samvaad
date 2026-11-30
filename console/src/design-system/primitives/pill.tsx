import { cva, type VariantProps } from "class-variance-authority";
import type { ReactNode } from "react";
import { cn } from "../../lib/cn";

// StatusPill (UI-TRD §4.3): soft-tinted bg + strong fg for call status / presence / health /
// delivery. `dot` size is the tiny variant for dense tables.
const pillVariants = cva("inline-flex items-center gap-1.5 font-medium capitalize", {
  variants: {
    tone: {
      success: "bg-success-bg text-success-fg",
      warning: "bg-warning-bg text-warning-fg",
      danger: "bg-danger-bg text-danger-fg",
      info: "bg-info-bg text-info-fg",
      neutral: "bg-neutral-bg text-neutral-fg",
    },
    size: {
      pill: "rounded-pill px-2 py-0.5 text-xs",
      dot: "gap-1.5 bg-transparent px-0 text-xs",
    },
  },
  defaultVariants: { tone: "neutral", size: "pill" },
});

const dotColor: Record<Tone, string> = {
  success: "bg-success-fg",
  warning: "bg-warning-fg",
  danger: "bg-danger-fg",
  info: "bg-info-fg",
  neutral: "bg-subtle",
};

export type Tone = "success" | "warning" | "danger" | "info" | "neutral";

export function StatusPill({
  tone = "neutral",
  size = "pill",
  className,
  children,
}: VariantProps<typeof pillVariants> & { className?: string; children: ReactNode }) {
  const t = (tone ?? "neutral") as Tone;
  return (
    <span className={cn(pillVariants({ tone, size }), className)}>
      {size === "dot" && <span className={cn("h-1.5 w-1.5 rounded-full", dotColor[t])} aria-hidden />}
      {children}
    </span>
  );
}

// toneForStatus maps the backend's free-form status strings (call status, presence, webhook
// delivery, health) to a semantic tone, so call-sites can pass a raw string.
export function toneForStatus(status: string): Tone {
  // Normalize hyphen/underscore variants so both vocabularies match (e.g. the webhook-facing
  // "no-answer" and the DB-canonical "no_answer" resolve to the same tone).
  const s = status.toLowerCase().replace(/-/g, "_");
  if (/^(completed|delivered|available|ok|up|healthy|ready|fresh|active|success)$/.test(s)) return "success";
  if (/^(failed|dead|error|down|unavailable|stale|rejected|no_answer|missed(_by_\w+)?)$/.test(s)) return "danger";
  if (/^(pending|queued|retrying|paused|on_call|warning|degraded)$/.test(s)) return "warning";
  if (/^(in_progress|ringing|dialing|info)$/.test(s)) return "info";
  return "neutral";
}

// StatusBadge keeps the legacy call-site shape (a raw status string) working on the new pill.
export function StatusBadge({ status }: { status: string }) {
  return <StatusPill tone={toneForStatus(status)}>{status}</StatusPill>;
}
