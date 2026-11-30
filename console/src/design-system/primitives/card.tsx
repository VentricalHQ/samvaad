import type { ReactNode } from "react";
import { cn } from "../../lib/cn";

// Card (UI-TRD §4.3): --surface + --border + faint shadow. The metric variant renders a big
// tabular number, a label, an optional delta, and a slot reserved for a sparkline (the charts
// land in the follow-up phase).
export function Card({ className, children }: { className?: string; children: ReactNode }) {
  return (
    <div className={cn("rounded-card border border-border bg-surface p-5 shadow-e-sm", className)}>{children}</div>
  );
}

export function MetricCard({
  label,
  value,
  delta,
  deltaTone = "neutral",
  sparkline,
}: {
  label: string;
  value: ReactNode;
  delta?: string;
  deltaTone?: "up" | "down" | "neutral";
  sparkline?: ReactNode;
}) {
  return (
    <Card>
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="tabular text-2xl font-semibold text-text">{value}</div>
          <div className="mt-1 text-xs font-medium uppercase tracking-wide text-subtle">{label}</div>
        </div>
        {/* sparkline slot — reserved for Recharts (deferred) */}
        {sparkline ? <div className="h-10 w-24 shrink-0">{sparkline}</div> : null}
      </div>
      {delta ? (
        <div
          className={cn(
            "mt-3 text-xs font-medium",
            deltaTone === "up" && "text-success-fg",
            deltaTone === "down" && "text-danger-fg",
            deltaTone === "neutral" && "text-muted",
          )}
        >
          {delta}
        </div>
      ) : null}
    </Card>
  );
}
