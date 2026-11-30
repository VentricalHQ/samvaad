import { LifecycleBadge } from "@/components/LifecycleBadge";
import { StatusPill } from "@/design-system";
import { cn } from "@/lib/cn";
import type { ModelSummary } from "@/lib/models";
import { dateText } from "./model";

// The versions, newest first: one row each with its status, whether it is current, and a one-line reason.
export function VersionList({ items, selected, onSelect, empty }: { items: ModelSummary[]; selected: string | null; onSelect: (v: string) => void; empty: string; name?: (m: ModelSummary) => string }) {
  if (!items.length) return <p className="rounded-card border border-border bg-surface p-4 text-sm text-muted">{empty}</p>;
  return (
    <ul className="divide-y divide-border overflow-hidden rounded-card border border-border bg-surface" aria-label="Versions">
      {items.map((m) => {
        const on = m.version === selected;
        return (
          <li key={`${m.family}@${m.version}`}>
            <button type="button" onClick={() => onSelect(m.version)} aria-current={on ? "true" : undefined}
              className={cn("block w-full border-l-2 px-4 py-3 text-left transition-colors hover:bg-surface-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring", on ? "border-accent bg-accent-soft" : "border-transparent")}>
              <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
                <span className="tabular text-sm font-semibold">{m.version}</span>
                {m.is_current && <StatusPill tone="success" className="normal-case">Current</StatusPill>}
                {m.kind === "experiment" ? <StatusPill tone="warning" className="normal-case">Experiment</StatusPill> : <LifecycleBadge status={m.status} />}
              </span>
              <span className="tabular mt-1 block text-xs text-subtle">{dateText(m.released_at ?? m.created_at)}{m.bump ? ` · ${m.bump}` : ""}</span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}
