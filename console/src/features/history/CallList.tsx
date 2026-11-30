import { useState } from "react";
import { NavLink } from "react-router-dom";
import { Search, SlidersHorizontal, X } from "lucide-react";
import { ModePill } from "@/components/ModePill";
import { OutcomePill } from "@/components/OutcomePill";
import { Skeleton, StatusPill } from "@/design-system";
import { cn } from "@/lib/cn";
import { formatTime, outcomeLabel } from "@/lib/format";
import type { CallSummary } from "@/lib/types";
import { humanOutcome, statusLabel } from "../human/model";
import type { HcStatus } from "@/lib/humanCalls";
import { activeFilterCount, durationSeconds, EMPTY_FILTERS, formatDuration, MAIN_OUTCOMES, SCORE_BANDS, type HistoryFilters, type Range } from "./model";

const RANGES: { range: Range; label: string }[] = [
  { range: "all", label: "All time" }, { range: "today", label: "Today" }, { range: "7d", label: "7 days" }, { range: "30d", label: "30 days" },
];

function Chip({ on, onClick, children }: { on: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      aria-pressed={on}
      onClick={onClick}
      className={cn(
        "rounded-pill border px-2.5 py-1 text-xs transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
        on ? "border-accent bg-accent-soft font-medium text-accent" : "border-border bg-surface text-muted hover:bg-surface-2 hover:text-text",
      )}
    >
      {children}
    </button>
  );
}

function Group({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div>
      <p className="mb-1.5 text-[11px] font-medium uppercase tracking-wide text-subtle">{title}</p>
      <div className="flex flex-wrap gap-1.5">{children}</div>
    </div>
  );
}

const toggle = <T,>(list: T[], v: T) => (list.includes(v) ? list.filter((x) => x !== v) : [...list, v]);

function Row({ r, suggestions }: { r: CallSummary; suggestions: number }) {
  const dur = durationSeconds(r.started_at, r.ended_at);
  return (
    <li>
      <NavLink
        to={`/history/${encodeURIComponent(r.id)}`}
        className={({ isActive }) =>
          cn(
            "block border-l-2 px-4 py-3 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring",
            isActive ? "border-accent bg-accent-soft/60" : "border-transparent hover:bg-surface-2",
          )
        }
      >
        <div className="flex items-baseline justify-between gap-2">
          <span className="truncate text-sm font-medium text-text">{r.name}</span>
          <span className="tabular shrink-0 text-sm font-semibold text-text" title="Lead score">{r.score ?? "—"}</span>
        </div>
        <div className="mt-0.5 flex items-center gap-2 text-xs text-muted">
          <span className="tabular">{formatTime(r.started_at)}</span>
          <span aria-hidden>·</span>
          <span className="tabular" title="Call duration">{formatDuration(dur)}</span>
        </div>
        <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
          {r.human ? (
            <>
              <StatusPill tone="info" className="normal-case">Human</StatusPill>
              {r.status && r.status !== "done" ? (
                <StatusPill tone={r.status === "failed" ? "danger" : "warning"} className="normal-case">{statusLabel(r.status as HcStatus)}</StatusPill>
              ) : r.humanOutcome ? (
                <StatusPill tone={humanOutcome(r.humanOutcome).tone} className="normal-case">{humanOutcome(r.humanOutcome).label}</StatusPill>
              ) : null}
            </>
          ) : (
            <>
              <OutcomePill outcome={r.outcome} />
              {r.mode && <ModePill mode={r.mode} />}
            </>
          )}
          {(r.writer_version ?? r.models?.writer_version) && <span className="tabular rounded-pill bg-neutral-bg px-1.5 py-px text-[11px] font-medium text-neutral-fg" title="The Samvaad Likho version that wrote this call's replies">Likho {r.writer_version ?? r.models?.writer_version}</span>}
          {suggestions > 0 && (
            <span className="rounded-pill bg-warning-bg px-1.5 py-px text-[11px] font-medium text-warning-fg" title="Suggestions learned from this call">
              {suggestions} suggestion{suggestions === 1 ? "" : "s"}
            </span>
          )}
        </div>
      </NavLink>
    </li>
  );
}

// The master list: search by lead or call id, filters, and one row per call. Selecting a row opens it on the right.
export function CallList({
  rows, loading, shown, filters, onFilters, suggestionsOf,
}: {
  rows: CallSummary[] | null;
  loading: boolean;
  shown: CallSummary[];
  filters: HistoryFilters;
  onFilters: (f: HistoryFilters) => void;
  suggestionsOf: (id: string) => number;
}) {
  const [open, setOpen] = useState(false);
  const active = activeFilterCount({ ...filters, q: "" });
  const set = (p: Partial<HistoryFilters>) => onFilters({ ...filters, ...p });

  return (
    <div className="flex min-h-0 flex-col overflow-hidden rounded-card border border-border bg-surface shadow-e-sm lg:h-full">
      <div className="shrink-0 space-y-2 border-b border-border p-3">
        <div className="relative">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-subtle" aria-hidden />
          <input
            value={filters.q}
            onChange={(e) => set({ q: e.target.value })}
            placeholder="Search lead name, file or call id"
            aria-label="Search calls by lead name or call id"
            className="h-9 w-full rounded-input border border-border bg-bg pl-9 pr-9 text-sm text-text placeholder:text-subtle focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60"
          />
          {filters.q && (
            <button type="button" aria-label="Clear search" onClick={() => set({ q: "" })} className="absolute right-2 top-1/2 -translate-y-1/2 rounded-md p-1 text-subtle hover:bg-surface-2 hover:text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
              <X className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
        <div className="flex items-center justify-between gap-2">
          <button
            type="button"
            aria-expanded={open}
            onClick={() => setOpen((o) => !o)}
            className="inline-flex h-8 items-center gap-1.5 rounded-input border border-border bg-surface px-2.5 text-xs font-medium text-text hover:bg-surface-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            <SlidersHorizontal className="h-3.5 w-3.5" aria-hidden />
            Filters
            {active > 0 && <span className="tabular rounded-pill bg-accent px-1.5 text-[11px] text-accent-fg">{active}</span>}
          </button>
          <span className="tabular text-xs text-subtle" aria-live="polite">
            {rows ? (shown.length === rows.length ? `${rows.length} calls` : `${shown.length} of ${rows.length} calls`) : ""}
          </span>
        </div>
        {open && (
          <div className="space-y-3 rounded-input bg-surface-2/50 p-3">
            <Group title="Caller">
              <Chip on={filters.caller === "any"} onClick={() => set({ caller: "any" })}>Anyone</Chip>
              <Chip on={filters.caller === "bot"} onClick={() => set({ caller: "bot" })}>Bot</Chip>
              <Chip on={filters.caller === "human"} onClick={() => set({ caller: "human" })}>Human</Chip>
            </Group>
            <Group title="Outcome">
              {[...MAIN_OUTCOMES, "other"].map((o) => <Chip key={o} on={filters.outcomes.includes(o)} onClick={() => set({ outcomes: toggle(filters.outcomes, o) })}>{o === "other" ? "Other" : outcomeLabel(o)}</Chip>)}
            </Group>
            <Group title="Mode">
              <Chip on={filters.modes.includes("script")} onClick={() => set({ modes: toggle(filters.modes, "script") })}>Script</Chip>
              <Chip on={filters.modes.includes("natural")} onClick={() => set({ modes: toggle(filters.modes, "natural") })}>Natural AI</Chip>
            </Group>
            <Group title="When">
              {RANGES.map((r) => <Chip key={r.range} on={filters.range === r.range} onClick={() => set({ range: r.range })}>{r.label}</Chip>)}
            </Group>
            <Group title="Score">
              {SCORE_BANDS.map((s) => <Chip key={s.band} on={filters.score === s.band} onClick={() => set({ score: s.band })}>{s.label}</Chip>)}
            </Group>
            <Group title="Learning">
              <Chip on={filters.hasSuggestions} onClick={() => set({ hasSuggestions: !filters.hasSuggestions })}>Has suggestions</Chip>
            </Group>
            {active > 0 && <button type="button" onClick={() => onFilters({ ...EMPTY_FILTERS, q: filters.q })} className="text-xs font-medium text-accent underline-offset-2 hover:underline">Clear filters</button>}
          </div>
        )}
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto">
        {loading ? (
          <div className="space-y-3 p-4" aria-busy="true" aria-label="Loading calls">
            {Array.from({ length: 6 }).map((_, i) => <div key={i} className="space-y-1.5"><Skeleton className="h-4 w-40" /><Skeleton className="h-3 w-56" /><Skeleton className="h-5 w-32" /></div>)}
          </div>
        ) : rows && rows.length === 0 ? (
          <p className="px-4 py-10 text-center text-sm text-muted">No calls yet. Finished calls are saved here with their transcript and recording.</p>
        ) : shown.length === 0 ? (
          <div className="px-4 py-10 text-center text-sm text-muted">
            <p>No calls match.</p>
            <button type="button" onClick={() => onFilters(EMPTY_FILTERS)} className="mt-2 font-medium text-accent underline-offset-2 hover:underline">Clear search and filters</button>
          </div>
        ) : (
          <ul className="divide-y divide-border">{shown.map((r) => <Row key={r.id} r={r} suggestions={suggestionsOf(r.id)} />)}</ul>
        )}
      </div>
    </div>
  );
}
