import type { VersionStats } from "@/lib/script";

const OUTCOME: Record<string, string> = { meeting: "Meeting booked", callback: "Callback", nq: "Not qualified", not_interested: "Not interested", other: "Other" };
function Tile({ label, value, foot }: { label: string; value: string; foot?: string }) {
  return (
    <div className="min-w-0 rounded-card border border-border bg-surface px-3 py-2.5">
      <p className="truncate text-xs text-muted">{label}</p>
      <p className="tabular mt-0.5 text-xl font-semibold leading-tight">{value}</p>
      {foot && <p className="tabular truncate text-xs text-subtle" title={foot}>{foot}</p>}
    </div>
  );
}

// How calls on this version went: outcome mix, repeats, FAQ misses and length. Nothing at all when there are no numbers yet.
export function StatsStrip({ stats }: { stats: VersionStats | undefined }) {
  if (!stats) return null;
  const pct = (n: number) => (stats.calls ? `${Math.round((n / stats.calls) * 100)}%` : "–");
  const top = Object.entries(stats.outcomes ?? {}).sort((a, b) => b[1] - a[1]).slice(0, 3);
  const len = stats.avg_call_s == null ? "–" : `${Math.floor(stats.avg_call_s / 60)}:${String(Math.round(stats.avg_call_s % 60)).padStart(2, "0")}`;
  return (
    <div className="grid grid-cols-2 gap-2 sm:[grid-template-columns:repeat(auto-fit,minmax(10rem,1fr))]" aria-label="How calls on this version went">
      <Tile label="Calls" value={String(stats.calls)} foot={top.map(([k, n]) => `${OUTCOME[k] ?? k} ${pct(n)}`).join(" · ")} />
      <Tile label="Repeats" value={String(stats.repeats)} foot={`${pct(stats.repeats)} of calls`} />
      <Tile label="FAQ misses" value={String(stats.faq_misses)} foot={`${pct(stats.faq_misses)} of calls`} />
      <Tile label="Average length" value={len} foot={stats.avg_questions != null ? `${stats.avg_questions.toFixed(1)} questions / call` : undefined} />
    </div>
  );
}
