import { LifecycleBadge } from "@/components/LifecycleBadge";
import { Switch } from "@/components/Switch";
import { StatusPill } from "@/design-system";
import { isStable } from "@/features/models/model";
import { cn } from "@/lib/cn";
import type { VersionMeta, VersionStats } from "@/lib/script";
import { whenText } from "./model";

const meetings = (s: VersionStats | undefined) => (s && s.calls ? `${Math.round(((s.outcomes?.meeting ?? 0) / s.calls) * 100)}% meetings` : null);

// The versions, newest first, the live one pinned on top, each with its status, who saved it and how its calls went.
export function VersionsPane({ versions, selected, onSelect, stats, stableOnly, onStableOnly }: { versions: VersionMeta[]; selected: string | null; onSelect: (v: string) => void; stats: Map<string, VersionStats>; stableOnly: boolean; onStableOnly: (v: boolean) => void }) {
  const live = versions.find((v) => v.is_live);
  const rest = versions.filter((v) => !v.is_live && (!stableOnly || isStable(v.status)));
  const rows = live ? [live, ...rest] : rest; // the live one always stays in view
  return (
    <div className="space-y-2.5">
      <Switch on={stableOnly} onChange={onStableOnly} label="Stable only" hint={stableOnly ? "live always shown" : undefined} />
      <ul className="divide-y divide-border overflow-hidden rounded-card border border-border bg-surface" aria-label="Versions">
        {rows.map((v) => {
          const on = v.version === selected;
          const s = stats.get(v.version);
          return (
            <li key={v.version}>
              <button type="button" onClick={() => onSelect(v.version)} aria-current={on ? "true" : undefined}
                className={cn("block w-full border-l-2 px-3 py-2 text-left transition-colors hover:bg-surface-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring", on ? "border-accent bg-accent-soft" : "border-transparent")}>
                <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
                  <span className="tabular text-sm font-semibold">{v.version}</span>
                  {v.is_live && <StatusPill tone="success" className="normal-case">Live</StatusPill>}
                  <LifecycleBadge status={v.status} />
                </span>
                <span className="mt-0.5 block truncate text-xs text-muted"><span className="tabular text-subtle">{whenText(v.created_at)}</span> · {v.author}{v.note ? ` · ${v.note}` : ""}</span>
                {v.bump_reason && <span className="block truncate text-xs text-subtle">{v.bump_reason}</span>}
                {s && <span className="tabular mt-0.5 block text-xs text-subtle">{s.calls} calls{meetings(s) ? ` · ${meetings(s)}` : ""}</span>}
              </button>
            </li>
          );
        })}
        {rows.length === 0 && <li className="p-3 text-sm text-muted">No stable versions yet.</li>}
      </ul>
    </div>
  );
}
