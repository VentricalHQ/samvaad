import { StatusPill } from "@/design-system";
import { cn } from "@/lib/cn";
import { formatTime } from "@/lib/format";
import type { ObjEntry } from "@/lib/objections";
import { sourceLabel } from "../objections/model";
import { flagsOf, guessOf, kindOf, KIND_SAYS, sourceKind, SOURCE_PILL } from "./rows";

// One inbox item as two compact lines: [kind] the remark or answer and when; then the reviewer's guess, where it came from and any warnings.
// Selecting it shows it on the right. The checkbox is for saving several at once.
export function ReviewListRow({ entry, current, selected, onSelect, onOpen }: { entry: ObjEntry; current: boolean; selected: boolean; onSelect: (on: boolean) => void; onOpen: () => void }) {
  const kind = kindOf(entry);
  const src = sourceKind(entry);
  const { flags } = flagsOf(entry.reason);
  return (
    <li data-entry-id={entry.id} className={cn("flex items-start gap-2.5 border-l-2 px-3 py-2", current ? "border-accent bg-accent-soft" : "border-transparent hover:bg-surface-2", selected && !current && "bg-accent-soft/40")}>
      <input type="checkbox" checked={selected} onChange={(e) => onSelect(e.target.checked)} aria-label={`Select: ${entry.text}`} className="mt-1 h-4 w-4 shrink-0 accent-[var(--accent)]" />
      <button type="button" onClick={onOpen} aria-current={current ? "true" : undefined} className="min-w-0 flex-1 rounded-input text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
        <span className="flex items-center gap-2">
          <span className="shrink-0" title={`${KIND_SAYS[kind].pill}: ${KIND_SAYS[kind].says}`}><StatusPill tone={kind === "answer" ? "info" : "neutral"} className="normal-case">{KIND_SAYS[kind].pill}</StatusPill></span>
          <span className="tabular ml-auto shrink-0 text-xs text-subtle">{formatTime(Date.parse(entry.updated_at) / 1000)}</span>
        </span>
        <span className="mt-1 block truncate text-sm text-text">“{entry.text}”</span>
        <span className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted">
          <span className="min-w-0 truncate" title="The AI reviewer's guess">{guessOf(entry)}</span>
          {src !== "other" ? <StatusPill tone={src === "human" ? "info" : "success"} className="normal-case">{SOURCE_PILL[src]}</StatusPill> : <span className="text-subtle">{sourceLabel(entry)}</span>}
          {flags.map((f) => <span key={f.label} title={f.detail ?? f.label}><StatusPill tone={f.tone} className="normal-case">{f.label}</StatusPill></span>)}
        </span>
      </button>
    </li>
  );
}
