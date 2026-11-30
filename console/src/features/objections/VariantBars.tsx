import { TriangleAlert } from "lucide-react";
import { cn } from "@/lib/cn";
import { MIN_USES, pct, type VariantRow } from "./model";

function Mini({ label, value, dim }: { label: string; value: number | null; dim: boolean }) {
  const w = value === null ? 0 : Math.round(value * 100);
  return (
    <span className="flex items-center gap-1.5" title={`${label} ${value === null ? "n/a" : pct(value)} of the times this was shown`}>
      <span className="text-subtle">{label}</span>
      <span className="h-1.5 w-14 overflow-hidden rounded-pill bg-surface-2" aria-hidden>
        <span className={cn("block h-full", dim ? "bg-subtle/40" : "bg-accent")} style={{ width: `${w}%` }} />
      </span>
      <span className="tabular w-8 text-text">{value === null ? "—" : pct(value)}</span>
    </span>
  );
}

// How a rebuttal has done on real calls: times shown, % where the customer carried on (recovered), and
// % that ended in a booked visit. Under MIN_USES it is greyed out as not enough data; the weakest
// variant that has enough data is flagged.
export function VariantBars({ row }: { row: VariantRow }) {
  const dim = !row.enough;
  return (
    <div className={cn("mt-1.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs", dim ? "text-subtle" : "text-muted")}>
      <span className="tabular" title="Times the bot used this line">Shown <span className={dim ? "" : "text-text"}>{row.shown}</span></span>
      <Mini label="Recovered" value={row.recovered} dim={dim} />
      <Mini label="Booked" value={row.booked} dim={dim} />
      {dim && <span className="italic">Not enough data (needs {MIN_USES} uses)</span>}
      {row.weakest && (
        <span className="inline-flex items-center gap-1 rounded-pill bg-warning-bg px-1.5 py-px font-medium text-warning-fg" title="Lowest recovered rate among the variants with enough data">
          <TriangleAlert className="h-3 w-3" aria-hidden />Weakest
        </span>
      )}
    </div>
  );
}
