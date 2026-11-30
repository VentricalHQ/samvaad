import { Check, HelpCircle, Minus, X } from "lucide-react";
import { cn } from "@/lib/cn";
import type { QualityBucket } from "@/lib/dataset";
import { QUALITY_ORDER, countText, nice, pctOf, topWithOther } from "./model";

// A ranked bar list for one measure (counts) across categories: thin bars on a recessive track, one colour (the measure is
// the same for every bar), the value at the end. The numbers are also in a table underneath, for anyone who wants them.
export function BarList({ title, data, unit = "calls", name = nice }: { title: string; data: Record<string, number>; unit?: string; name?: (k: string) => string }) {
  const rows = topWithOther(data);
  const total = Object.values(data).reduce((a, n) => a + n, 0);
  const max = Math.max(1, ...rows.map((r) => r.n));
  return (
    <figure className="min-w-0 rounded-card border border-border bg-surface p-4" aria-label={title}>
      <figcaption className="mb-3 flex items-baseline justify-between gap-2"><span className="text-sm font-semibold">{title}</span><span className="tabular text-xs text-subtle">{countText(total)} {unit}</span></figcaption>
      {rows.length === 0 ? <p className="text-sm text-muted">No data yet.</p> : (
        <ul className="space-y-1.5">
          {rows.map((r) => (
            <li key={r.label} className="grid grid-cols-[minmax(5rem,9rem)_minmax(0,1fr)_auto] items-center gap-x-2.5" title={`${name(r.label)}: ${r.n.toLocaleString("en-IN")} ${unit} (${pctOf(r.n, total)})`}>
              <span className="truncate text-sm">{r.other ? r.label : name(r.label)}</span>
              <span className="h-2 overflow-hidden rounded-r-[4px] bg-surface-2"><span className={cn("block h-full rounded-r-[4px]", r.other ? "bg-subtle" : "bg-accent")} style={{ width: `${(r.n / max) * 100}%` }} /></span>
              <span className="tabular w-20 text-right text-xs"><span className="text-text">{countText(r.n)}</span> <span className="text-subtle">{pctOf(r.n, total)}</span></span>
            </li>
          ))}
        </ul>
      )}
      {rows.length > 0 && (
        <details className="mt-3"><summary className="cursor-pointer text-xs font-medium text-accent">View as a table</summary>
          <table className="mt-2 w-full text-sm"><tbody>{Object.entries(data).sort((a, b) => b[1] - a[1]).map(([k, n]) => <tr key={k} className="border-t border-border first:border-0"><td className="py-1 text-muted">{name(k)}</td><td className="tabular py-1 text-right">{countText(n)}</td></tr>)}</tbody></table>
        </details>
      )}
    </figure>
  );
}

const Q: Record<QualityBucket, { label: string; bar: string; Icon: typeof Check; ink: string }> = {
  good: { label: "Good", bar: "bg-success-fg", Icon: Check, ink: "text-success-fg" },
  average: { label: "Average", bar: "bg-warning-fg", Icon: Minus, ink: "text-warning-fg" },
  bad: { label: "Bad", bar: "bg-danger-fg", Icon: X, ink: "text-danger-fg" },
  unrated: { label: "Unrated", bar: "bg-subtle", Icon: HelpCircle, ink: "text-subtle" },
};
export const qualityLabel = (q: QualityBucket) => Q[q].label;

// Call quality as one segmented bar with a 2px gap between segments. Good, average and bad also carry an icon and the number,
// so the colours are never the only way to tell them apart.
export function QualityBar({ data }: { data: Partial<Record<QualityBucket, number>> }) {
  const order: QualityBucket[] = [...QUALITY_ORDER, ...((data.unrated ?? 0) > 0 ? (["unrated"] as const) : [])];
  const total = order.reduce((a, q) => a + (data[q] ?? 0), 0);
  return (
    <figure className="min-w-0 rounded-card border border-border bg-surface p-4" aria-label="Call quality">
      <figcaption className="mb-3 flex items-baseline justify-between gap-2"><span className="text-sm font-semibold">Call quality</span><span className="tabular text-xs text-subtle">{countText(total)} calls</span></figcaption>
      {total === 0 ? <p className="text-sm text-muted">No data yet.</p> : (
        <>
          <div className="flex h-3 gap-0.5 overflow-hidden rounded-[4px]" role="img" aria-label={order.map((q) => `${Q[q].label} ${pctOf(data[q] ?? 0, total)}`).join(", ")}>
            {order.filter((q) => (data[q] ?? 0) > 0).map((q) => <span key={q} className={cn("h-full", Q[q].bar)} style={{ width: `${((data[q] ?? 0) / total) * 100}%` }} title={`${Q[q].label}: ${(data[q] ?? 0).toLocaleString("en-IN")} (${pctOf(data[q] ?? 0, total)})`} />)}
          </div>
          <ul className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
            {order.map((q) => { const { Icon } = Q[q]; return (
              <li key={q} className="min-w-0"><p className="flex items-center gap-1.5 text-xs text-muted"><Icon className={cn("h-3.5 w-3.5", Q[q].ink)} aria-hidden />{Q[q].label}</p><p className="tabular text-lg font-semibold leading-tight">{countText(data[q] ?? 0)}</p><p className="tabular text-xs text-subtle">{pctOf(data[q] ?? 0, total)}</p></li>
            ); })}
          </ul>
        </>
      )}
    </figure>
  );
}
