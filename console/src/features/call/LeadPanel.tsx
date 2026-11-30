import { Check, Circle, HelpCircle, Loader2, TriangleAlert, X } from "lucide-react";
import { Card, StatusPill } from "@/design-system";
import { cn } from "@/lib/cn";
import { humanize, initials } from "@/lib/format";
import { DEFAULT_OPTIONAL_STAGES } from "./callState";
import { detailGroups, qualificationRows, type DetailRow, type RowStatus } from "./qualify";

function Heading({ children }: { children: string }) {
  return <h3 className="mb-2 text-xs font-medium uppercase tracking-wide text-subtle">{children}</h3>;
}

function StatusIcon({ status }: { status: RowStatus }) {
  switch (status) {
    case "pass": return <Check className="h-4 w-4 text-success-fg" aria-label="passed" />;
    case "fail": return <X className="h-4 w-4 text-danger-fg" aria-label="failed" />;
    case "warn": return <TriangleAlert className="h-4 w-4 text-warning-fg" aria-label="needs follow-up" />;
    case "current": return <Loader2 className="h-4 w-4 animate-spin text-accent" aria-label="asking now" />;
    default: return <HelpCircle className="h-4 w-4 text-subtle" aria-label="not asked yet" />;
  }
}

// The five SOP gates in order, each ✓ / ✗ / ! / ? / spinner with the captured value on the right.
export function QualificationChecklist({ fields, flags, stage }: { fields: Record<string, unknown>; flags: string[]; stage: string | null }) {
  const rows = qualificationRows(fields, flags, stage);
  return (
    <ul className="space-y-2">
      {rows.map((r) => (
        <li key={r.key} className="flex items-start gap-2.5 text-sm">
          <span className="mt-0.5 shrink-0"><StatusIcon status={r.status} /></span>
          <span className={cn("min-w-0 flex-1", r.status === "pending" && "text-muted", r.status === "current" && "font-medium")}>{r.label}</span>
          <span className={cn("max-w-[48%] break-words text-right", r.value ? "text-text" : "text-subtle")}>{r.value ?? "—"}</span>
        </li>
      ))}
    </ul>
  );
}

function DetailList({ rows }: { rows: DetailRow[] }) {
  return (
    <dl className="space-y-1.5 text-sm">
      {rows.map((r) => (
        <div key={r.label} className="flex items-baseline justify-between gap-3">
          <dt className="text-muted">{r.label}</dt>
          <dd className={cn("min-w-0 break-words text-right", r.value ? "text-text" : "text-subtle")}>{r.value ?? "—"}</dd>
        </div>
      ))}
    </dl>
  );
}

// "Details" are always collected; "Details (if mentioned)" are the optional stages, filled in only when
// the customer volunteers them and never asked about on their own.
export function LeadDetails({ fields, flags, callback = null, optionalStages = DEFAULT_OPTIONAL_STAGES, headings = false }: {
  fields: Record<string, unknown>; flags: string[]; callback?: string | null; optionalStages?: readonly string[]; headings?: boolean;
}) {
  const g = detailGroups(fields, callback, optionalStages);
  return (
    <>
      {headings && <Heading>Details</Heading>}
      <DetailList rows={g.core} />
      {g.optional.length > 0 && (
        <div className="mt-4">
          <Heading>Details (if mentioned)</Heading>
          <DetailList rows={g.optional} />
        </div>
      )}
      {flags.length > 0 && (
        <div className="mt-3 flex flex-wrap gap-1.5">
          {flags.map((f) => (
            <StatusPill key={f} tone="warning" className="normal-case">
              <TriangleAlert className="h-3 w-3" />
              {humanize(f)}
            </StatusPill>
          ))}
        </div>
      )}
    </>
  );
}

// Left column: who is on the line and how far they have qualified.
export function LeadPanel({ name, fields, flags, stage, callback = null, optionalStages = DEFAULT_OPTIONAL_STAGES }: { name: string | null; fields: Record<string, unknown>; flags: string[]; stage: string | null; callback?: string | null; optionalStages?: readonly string[] }) {
  return (
    <Card className="space-y-5">
      <div className="flex items-center gap-3">
        <span className={cn(
          "flex h-12 w-12 shrink-0 items-center justify-center rounded-full text-md font-semibold",
          name ? "bg-accent-soft text-accent" : "bg-surface-2 text-subtle",
        )}>
          {name ? initials(name) : <Circle className="h-5 w-5" />}
        </span>
        <div className="min-w-0">
          <p className="truncate text-md font-semibold">{name ?? "No lead yet"}</p>
          <p className="text-xs text-subtle">Lead qualification call</p>
        </div>
      </div>
      <section>
        <Heading>Qualification</Heading>
        <QualificationChecklist fields={fields} flags={flags} stage={stage} />
      </section>
      <section>
        <LeadDetails fields={fields} flags={flags} callback={callback} optionalStages={optionalStages} headings />
      </section>
    </Card>
  );
}
