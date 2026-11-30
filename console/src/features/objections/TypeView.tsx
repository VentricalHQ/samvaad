import { useEffect } from "react";
import { Card } from "@/design-system";
import { cn } from "@/lib/cn";
import type { EntryPatch, ObjEntry, ObjKind } from "@/lib/objections";
import { AddInput } from "./AddInput";
import { CONVERT_HINT } from "./Converted";
import { EntryRow, ROW_GRID } from "./EntryRow";
import { entriesFor, tabsFor, typeLabel, variantRows } from "./model";
import type { VariantStat } from "@/lib/objections";

// One objection type: tabs for the kinds of entry (examples, look-alikes, rebuttals, reassurance), each a
// compact table. Rebuttal and reassurance rows carry their real-call stats.
export function TypeView({
  type, tab, onTab, items, flows, stats, focusId, onCreate, onChange, onDelete, kinds, noteFor,
}: {
  type: string;
  tab: ObjKind;
  onTab: (k: ObjKind) => void;
  items: ObjEntry[];
  flows: string[];
  stats: VariantStat[] | null; // null: not loaded (or an older server): hide the bars
  focusId: string | null;
  onCreate: (type: string, kind: ObjKind, text: string) => Promise<unknown>;
  onChange: (id: string, patch: EntryPatch) => Promise<unknown>;
  onDelete: (id: string) => Promise<unknown>;
  noteFor?: (e: ObjEntry) => { label: string; muted: boolean } | null; // a small label per row (Script page: is it in use for this version?)
  kinds?: ObjKind[]; // show only these kinds of entry (Review: what the bot RECOGNISES; Script: what it SAYS)
}) {
  const tabs = tabsFor(type).filter((t) => !kinds || kinds.includes(t.kind));
  const current = tabs.find((t) => t.kind === tab) ?? tabs[0];
  const entries = entriesFor(items, type, current.kind);
  const spoken = current.kind === "rebuttal" || current.kind === "reassure";
  const rows = stats && spoken ? variantRows(stats, entries.map((e) => e.id)) : null;

  // Jumped here from search: bring the entry into view.
  useEffect(() => {
    if (!focusId) return;
    document.querySelector(`[data-entry-id="${CSS.escape(focusId)}"]`)?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [focusId, tab, type]);

  return (
    <div className="min-w-0 space-y-4">
      <h2 className="text-md font-semibold">{typeLabel(type)}</h2>
      <div role="tablist" aria-label={`${typeLabel(type)} entries`} className="-mx-4 flex gap-1 overflow-x-auto border-b border-border px-4 md:mx-0 md:px-0">
        {tabs.map((t) => {
          const mine = items.filter((i) => i.type === type && i.kind === t.kind);
          const waiting = mine.filter((i) => i.status === "suggested").length;
          const on = t.kind === current.kind;
          return (
            <button
              key={t.kind}
              role="tab"
              type="button"
              id={`tab-${t.kind}`}
              aria-selected={on}
              aria-controls="entries-panel"
              onClick={() => onTab(t.kind)}
              className={cn(
                "-mb-px flex shrink-0 items-center gap-2 border-b-2 px-3 py-2 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                on ? "border-accent font-medium text-accent" : "border-transparent text-muted hover:text-text",
              )}
            >
              {t.title}
              <span className="tabular text-xs text-subtle">{mine.length}</span>
              {waiting > 0 && <span className="rounded-pill bg-warning-bg px-1.5 py-px text-[11px] font-medium text-warning-fg">{waiting}</span>}
            </button>
          );
        })}
      </div>

      <Card className="p-0" >
        <div id="entries-panel" role="tabpanel" aria-labelledby={`tab-${current.kind}`}>
          <p className="px-4 pb-3 pt-4 text-xs text-muted">{current.hint}</p>
          {entries.length === 0 ? (
            <p className="border-t border-border px-4 py-8 text-center text-sm text-subtle">Nothing here yet. Add one below, or use Actions to generate suggestions.</p>
          ) : (
            <>
              <div className={cn("hidden border-t border-border bg-surface-2/50 px-4 py-2 text-xs font-medium uppercase tracking-wide text-subtle", ROW_GRID, "md:grid")} aria-hidden>
                <span>Text</span><span>Flows</span><span>Status</span><span>Source</span><span className="text-right">Actions</span>
              </div>
              <ul className="divide-y divide-border border-t border-border">
                {entries.map((e) => (
                  <EntryRow key={e.id} entry={e} flows={flows} stats={rows?.[e.id]} focused={focusId === e.id} onChange={onChange} onDelete={onDelete} note={noteFor?.(e) ?? undefined} />
                ))}
              </ul>
            </>
          )}
          <AddInput placeholder={current.placeholder} hint={current.kind === "rebuttal" || current.kind === "reassure" ? CONVERT_HINT : undefined} onAdd={(text) => onCreate(type, current.kind, text)} />
        </div>
      </Card>
    </div>
  );
}
