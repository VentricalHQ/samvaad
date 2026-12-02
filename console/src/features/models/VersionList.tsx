import { useState } from "react";
import { LifecycleBadge } from "@/components/LifecycleBadge";
import { StatusPill } from "@/design-system";
import { cn } from "@/lib/cn";
import type { ModelSummary } from "@/lib/models";
import { dateText, isStable, monthGroups } from "./model";

const SHOWN = 6; // the newest versions; the rest are behind "Show older"
const dot = (m: ModelSummary) => (isStable(m.status) ? "bg-success-fg" : m.status?.toLowerCase() === "deprecated" || !m.status ? "bg-border" : "bg-sun");

// The versions, newest first, grouped by month: a status dot, the version, a Current tag and the date.
// The selected version is always visible, and a search shows every match.
export function VersionList({ items, selected, onSelect, empty, searching }: { items: ModelSummary[]; selected: string | null; onSelect: (v: string) => void; empty: string; searching?: boolean }) {
  const [more, setMore] = useState(false);
  if (!items.length) return <p className="rounded-card border border-border bg-surface p-4 text-sm text-muted">{empty}</p>;
  const idx = items.findIndex((m) => m.version === selected);
  const all = more || searching || items.length <= SHOWN || idx >= SHOWN;
  const visible = all ? items : items.slice(0, SHOWN);
  return (
    <div aria-label="Versions">
      {monthGroups(visible, (m) => m.released_at ?? m.created_at).map((g) => (
        <section key={g.label} className="mb-3">
          <h4 className="mb-1.5 text-xs font-semibold text-subtle">{g.label}</h4>
          <ul className="space-y-1.5">
            {g.items.map((m) => {
              const on = m.version === selected;
              return (
                <li key={`${m.family}@${m.version}`}>
                  <button type="button" onClick={() => onSelect(m.version)} aria-current={on ? "true" : undefined}
                    className={cn("flex w-full items-center gap-2.5 rounded-card border px-3 py-2 text-left transition-colors hover:bg-surface-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring", on ? "border-accent bg-accent-soft" : "border-border bg-surface")}>
                    <span aria-hidden className={cn("h-2.5 w-2.5 shrink-0 rounded-full", dot(m))} />
                    <span className="tabular text-sm font-semibold">{m.version}</span>
                    {m.is_current && <StatusPill tone="success" className="normal-case">Current</StatusPill>}
                    {m.kind === "experiment" ? <StatusPill tone="warning" className="normal-case">Experiment</StatusPill> : !isStable(m.status) && <LifecycleBadge status={m.status} />}
                    <span className="tabular ml-auto text-xs text-subtle">{dateText(m.released_at ?? m.created_at).replace(/ \d{4}$/, "")}</span>
                  </button>
                </li>
              );
            })}
          </ul>
        </section>
      ))}
      {!all && <button type="button" onClick={() => setMore(true)} className="px-1 text-sm text-accent hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">Show older ({items.length - SHOWN}) →</button>}
    </div>
  );
}
