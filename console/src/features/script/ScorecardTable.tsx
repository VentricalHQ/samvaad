import { useEffect, useState } from "react";
import { ErrorState, Skeleton } from "@/design-system";
import { cn } from "@/lib/cn";
import { LABEL, TARGET_KEYS, check, fmt, fmtTarget, goalsFrom, scorecardApi, sourceText, valueOf, type ScorecardGroups, type TargetKey } from "@/lib/scorecard";

const BENCH = ["bot_words_per_turn", "ack_rate", "ji_rate", "questions_per_min"] as const;
const pct = (v: number | null | undefined) => (v == null ? "–" : `${Math.round(v * 100)}%`);

const COLS: TargetKey[] = TARGET_KEYS;

// Every script version side by side, with and without Samvaad leading: one row per group, the metrics as columns, and what human agents did as the last rows.
export function ScorecardTable({ version }: { version: string }) {
  const [data, setData] = useState<ScorecardGroups | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const load = () => { setError(null); scorecardApi.groups().then(setData, (e: Error) => setError(e)); };
  useEffect(load, []);

  if (error) return <ErrorState error={error} onRetry={load} />;
  if (!data) return <Skeleton className="h-40 w-full" />;
  if (data.groups.length === 0) return <p className="rounded-card border border-border bg-surface p-4 text-sm text-muted">No calls have been scored yet.</p>;

  const { groups, benchmark: b, definitions: d } = data;
  const goals = goalsFrom(data.targets, b);
  const t = goals.targets;
  const th = "px-3 py-1.5 text-right font-medium";
  return (
    <div className="space-y-2">
      <p className="text-xs text-muted">Averages over each group's calls. Green is within the target, amber is outside it. Targets are {sourceText(goals)}, within 20%; first audio no slower than 1000 ms.</p>
      <div className="overflow-x-auto rounded-card border border-border bg-surface">
        <table className="w-full min-w-[44rem] text-sm">
          <thead>
            <tr className="border-b border-border text-left text-xs text-subtle">
              <th className="px-3 py-1.5 font-medium">Script</th>
              <th className={th}>Calls</th>
              {COLS.map((k) => <th key={k} className={th} title={d[k]}>{LABEL[k]}</th>)}
              <th className={th} title={d.question_order}>Question order</th>
            </tr>
            <tr className="border-b border-border text-right text-xs text-subtle">
              <td className="px-3 py-1 text-left" title={sourceText(goals)}>Target</td>
              <td />
              {COLS.map((k) => <td key={k} className="tabular px-3 py-1">{fmtTarget(k, t)}</td>)}
              <td />
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {groups.map((g) => (
              <tr key={`${g.script_version}-${g.samvad_led}`} className={cn(g.script_version === version && "bg-accent-soft/40")}>
                <td className="px-3 py-1.5"><span className="tabular font-medium">{g.script_version ?? "Not recorded"}</span><span className="ml-2 text-xs text-muted">{g.samvad_led ? "Samvaad-led" : "not Samvaad-led"}</span></td>
                <td className="tabular px-3 py-1.5 text-right">{g.calls}</td>
                {COLS.map((k) => {
                  const v = valueOf(g.metrics, k);
                  const s = check(k, v, t);
                  return <td key={k} className={cn("tabular px-3 py-1.5 text-right", s === "within" && "text-success-fg", s === "outside" && "text-warning-fg")}>{fmt(k, v)}</td>;
                })}
                <td className="tabular px-3 py-1.5 text-right">{pct(g.metrics.question_order_score)}</td>
              </tr>
            ))}
          </tbody>
          <tbody className="divide-y divide-border border-t border-border bg-surface-2 text-muted">
            {b ? (["Hot", "Cold"] as const).map((kind) => (
              <tr key={kind}>
                <td className="px-3 py-1.5">Human, same definition ({kind.toLowerCase()})</td>
                <td className="tabular px-3 py-1.5 text-right">{b[kind].calls}</td>
                {COLS.map((k) => <td key={k} className="tabular px-3 py-1.5 text-right">{(BENCH as readonly string[]).includes(k) ? fmt(k, b[kind][k as (typeof BENCH)[number]]) : "–"}</td>)}
                <td className="px-3 py-1.5 text-right">–</td>
              </tr>
            )) : (
              <tr><td colSpan={COLS.length + 3} className="px-3 py-1.5 text-xs">The human benchmark has not been loaded on this server yet.</td></tr>
            )}
          </tbody>
        </table>
      </div>
      {groups.some((g) => g.script_version === null) && <p className="text-xs text-subtle">“Not recorded” is calls made before scripts were stamped on calls.</p>}
    </div>
  );
}
