import type { ReactNode } from "react";
import { ChevronRight } from "lucide-react";
import { cn } from "../../lib/cn";

// Disclosure (UI-TRD §4.3): a token-styled progressive-disclosure section built on native
// <details>/<summary> — no JS state, keyboard + screen-reader behaviour for free, and the open
// state survives re-renders. `badge` surfaces how much is hidden inside (e.g. the number of
// active filters), so a collapsed section never hides state silently.
export function Disclosure({
  summary,
  badge,
  defaultOpen,
  className,
  children,
}: {
  summary: string;
  badge?: string | number;
  defaultOpen?: boolean;
  className?: string;
  children: ReactNode;
}) {
  return (
    <details open={defaultOpen} className={cn("group rounded-card border border-border bg-surface", className)}>
      <summary className="flex cursor-pointer list-none items-center gap-2 rounded-card px-4 py-2.5 text-sm font-medium text-text hover:bg-surface-2 [&::-webkit-details-marker]:hidden">
        <ChevronRight className="h-4 w-4 shrink-0 text-subtle transition-transform group-open:rotate-90" />
        <span>{summary}</span>
        {badge ? (
          <span className="rounded-full bg-accent/10 px-2 py-0.5 text-xs font-medium tabular text-accent">{badge}</span>
        ) : null}
      </summary>
      <div className="border-t border-border p-4">{children}</div>
    </details>
  );
}
