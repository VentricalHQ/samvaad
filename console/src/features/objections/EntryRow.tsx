import { useState } from "react";
import { Check, ListFilter, Pencil, Trash2 } from "lucide-react";
import { Popover } from "@/components/Popover";
import { Button, StatusPill } from "@/design-system";
import { cn } from "@/lib/cn";
import type { EntryPatch, ObjEntry } from "@/lib/objections";
import { flowChips, flowLabel, isAllFlows, sourceLabel, toggleFlow, type VariantRow } from "./model";
import { CONVERT_HINT, WrittenAs } from "./Converted";
import { VariantBars } from "./VariantBars";

// Column layout shared by the table header and every row (desktop); on a phone each row stacks.
export const ROW_GRID = "md:grid md:grid-cols-[minmax(0,1fr)_104px_92px_112px_124px] md:items-start md:gap-3";

const iconBtn =
  "inline-flex h-8 w-8 items-center justify-center rounded-input text-muted transition-colors hover:bg-surface-2 hover:text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:pointer-events-none disabled:opacity-50";

// One entry as a compact table row: text (with rebuttal stats beneath), flows, status, source, actions.
// Edit and delete-confirm happen in place; a server rejection shows right under the thing that caused it.
export function EntryRow({
  entry, flows, stats, focused, onChange, onDelete, note,
}: {
  entry: ObjEntry;
  flows: string[];
  stats?: VariantRow;
  focused?: boolean; // just jumped to from search: ring it
  onChange: (id: string, patch: EntryPatch) => Promise<unknown>;
  onDelete: (id: string) => Promise<unknown>;
  note?: { label: string; muted: boolean }; // Script page: does the version being viewed use this reply? (greyed when it does not)
}) {
  const [mode, setMode] = useState<"view" | "edit" | "confirm">("view");
  const [draft, setDraft] = useState(entry.text);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [flowsOpen, setFlowsOpen] = useState(false);
  const suggested = entry.status === "suggested";

  const run = async (fn: () => Promise<unknown>, done?: () => void) => {
    setBusy(true);
    setError(null);
    try { await fn(); done?.(); } catch (e) { setError(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); }
  };
  const save = () => {
    const text = draft.trim();
    if (text === entry.text) return setMode("view");
    void run(() => onChange(entry.id, { text }), () => setMode("view"));
  };
  const cancelEdit = () => { setMode("view"); setDraft(entry.text); setError(null); };

  return (
    <li
      data-entry-id={entry.id}
      className={cn("px-4 py-3 transition-shadow", suggested && "bg-warning-bg/30", focused && "ring-2 ring-inset ring-accent", note?.muted && "opacity-60", ROW_GRID)}
    >
      <div className="min-w-0">
        {mode === "edit" ? (
          <div className="space-y-2">
            <textarea
              autoFocus
              value={draft}
              rows={2}
              aria-label="Edit text"
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) save(); if (e.key === "Escape") cancelEdit(); }}
              className="w-full rounded-input border border-border bg-surface px-3 py-2 text-sm text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60"
            />
            {(entry.kind === "rebuttal" || entry.kind === "reassure") && <p className="text-xs text-muted">{CONVERT_HINT}</p>}
            <div className="flex gap-2">
              <Button size="sm" loading={busy} disabled={!draft.trim()} onClick={save}>Save</Button>
              <Button size="sm" variant="secondary" disabled={busy} onClick={cancelEdit}>Cancel</Button>
            </div>
          </div>
        ) : (
          <>
            <p className="break-words text-sm text-text">{entry.text}</p>
            <WrittenAs entry={entry} />
          </>
        )}
        {entry.defer && mode !== "edit" && <p className="mt-1 text-xs text-muted">Defers to the expert visit instead of answering.</p>}
        {stats && mode !== "edit" && <VariantBars row={stats} />}
        {error && <p role="alert" className="mt-1.5 text-xs text-danger-fg">{error}</p>}
      </div>

      <div className="mt-2 flex flex-wrap gap-1 md:mt-0.5">
        {flowChips(entry.flows).map((c) => <span key={c} className="rounded-pill bg-surface-2 px-2 py-0.5 text-xs text-muted">{c}</span>)}
      </div>

      <div className="mt-2 md:mt-0">
        <StatusPill tone={suggested ? "warning" : "success"} className="normal-case">{suggested ? "Suggested" : "Approved"}</StatusPill>
      </div>

      <div className="mt-1 text-xs text-subtle md:mt-1">{sourceLabel(entry)}{note && <span className={note.muted ? "text-subtle" : "text-muted"} title="Whether the script version being viewed uses this reply"> · {note.label}</span>}</div>

      <div className="relative mt-2 flex items-center gap-0.5 md:mt-[-4px] md:justify-end">
        {suggested && (
          <button type="button" aria-label="Approve" title="Approve" className={cn(iconBtn, "text-success-fg hover:text-success-fg")} disabled={busy} onClick={() => void run(() => onChange(entry.id, { status: "approved" }))}>
            <Check className="h-4 w-4" />
          </button>
        )}
        <button type="button" aria-label="Edit" title="Edit" className={iconBtn} disabled={busy || mode === "edit"} onClick={() => { setDraft(entry.text); setMode("edit"); }}>
          <Pencil className="h-4 w-4" />
        </button>
        <button type="button" data-popover-trigger aria-label="Flows" title="Which flows use this" aria-expanded={flowsOpen} className={iconBtn} disabled={busy} onClick={() => setFlowsOpen((o) => !o)}>
          <ListFilter className="h-4 w-4" />
        </button>
        <button type="button" aria-label="Delete" title="Delete" className={cn(iconBtn, "hover:text-danger-fg")} disabled={busy} onClick={() => setMode("confirm")}>
          <Trash2 className="h-4 w-4" />
        </button>
        <Popover open={flowsOpen} onClose={() => setFlowsOpen(false)} align="right" label="Which flows use this entry" className="top-full w-60">
          <p className="mb-2 text-xs font-medium text-muted">Used in</p>
          <ul className="space-y-1">
            {["all", ...flows].map((f) => {
              const checked = f === "all" ? isAllFlows(entry.flows) : !isAllFlows(entry.flows) && entry.flows.includes(f);
              return (
                <li key={f}>
                  <label className="flex cursor-pointer items-center gap-2 rounded-input px-1.5 py-1 text-sm hover:bg-surface-2">
                    <input type="checkbox" checked={checked} disabled={busy} onChange={() => void run(() => onChange(entry.id, { flows: toggleFlow(entry.flows, f) }))} className="h-4 w-4 accent-[var(--accent)]" />
                    {flowLabel(f)}
                  </label>
                </li>
              );
            })}
          </ul>
        </Popover>
      </div>

      {mode === "confirm" && (
        <div role="alert" className="col-span-full mt-2 flex flex-wrap items-center gap-2 rounded-input bg-danger-bg/50 px-3 py-2 text-xs md:mt-1">
          <span className="text-danger-fg">Delete this entry?</span>
          <Button size="sm" variant="danger" loading={busy} onClick={() => void run(() => onDelete(entry.id))}>Delete</Button>
          <Button size="sm" variant="secondary" disabled={busy} onClick={() => setMode("view")}>Keep</Button>
        </div>
      )}
    </li>
  );
}
