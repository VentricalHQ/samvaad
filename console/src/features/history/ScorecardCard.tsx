import { useEffect, useState } from "react";
import { Card, Skeleton, StatusPill } from "@/design-system";
import { LABEL, TARGET_KEYS, check, fmt, fmtTarget, goalsFrom, scorecardApi, sourceText, valueOf, type CallScorecard } from "@/lib/scorecard";

const BENCH = ["bot_words_per_turn", "ack_rate", "ji_rate", "questions_per_min"] as const; // the benchmark has no first-audio figure

const pct = (v: number | null | undefined) => (v == null ? "–" : `${Math.round(v * 100)}%`);

// How human the bot sounded on this call: each metric next to its target and what human agents did, counted the same way.
export function ScorecardCard({ callId }: { callId: string }) {
  const [sc, setSc] = useState<CallScorecard | null | undefined>(undefined); // undefined: loading, null: no scorecard
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let live = true;
    setSc(undefined);
    setFailed(false);
    scorecardApi.call(callId).then((r) => live && setSc(r), () => live && setFailed(true));
    return () => { live = false; };
  }, [callId]);

  if (failed) return <Card><p className="text-sm text-muted">The scorecard could not be loaded.</p></Card>;
  if (sc === undefined) return <Skeleton className="h-48 w-full" />;
  if (sc === null) return <Card><p className="text-sm text-muted">There is no scorecard for this call.</p></Card>;

  const { metrics: m, benchmark: b, definitions: d } = sc;
  const goals = goalsFrom(sc.targets, b);
  const t = goals.targets;
  const extra: [string, string, string][] = [
    ["Repeated asks", String(m.repeated_asks ?? "–"), "repeated_asks"],
    ["Identical replies", String(m.identical_replies ?? "–"), "identical_replies"],
    ["Barge-ins", String(m.barge_ins ?? "–"), "barge_ins"],
    ["Question order", pct(m.question_order?.score), "question_order"],
    ["Samvaad's share", pct(m.samvad_share), "samvad_share"],
    ["Customer repeat complaints", String(m.customer_repeat_complaint ?? "–"), "customer_repeat_complaint"],
  ];

  return (
    <Card className="space-y-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-xs font-medium uppercase tracking-wide text-subtle">Human-likeness</h3>
        <p className="tabular text-xs text-muted">script {sc.script_version ?? "not recorded"} · {sc.samvad_led ? "Samvaad-led" : "not Samvaad-led"} · {sc.turns.bot_replies} bot replies</p>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[34rem] text-sm">
          <thead>
            <tr className="text-left text-xs text-subtle">
              <th className="py-1 pr-3 font-medium">Metric</th>
              <th className="px-3 py-1 text-right font-medium">This call</th>
              <th className="px-3 py-1 text-right font-medium" title={sourceText(goals)}>Target</th>
              <th className="px-3 py-1 text-right font-medium" title="Human agents on hot calls, counted the same way as the bot">Human, hot</th>
              <th className="px-3 py-1 text-right font-medium" title="Human agents on cold calls, counted the same way as the bot">Human, cold</th>
              <th className="py-1 pl-3 font-medium"><span className="sr-only">Against the target</span></th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {TARGET_KEYS.map((k) => {
              const v = valueOf(m, k);
              const s = check(k, v, t);
              const bench = (BENCH as readonly string[]).includes(k);
              return (
                <tr key={k} title={d[k]}>
                  <td className="py-1.5 pr-3">{LABEL[k]}</td>
                  <td className="tabular px-3 py-1.5 text-right font-semibold">{fmt(k, v)}{k === "first_audio_ms" && m.first_audio_ms?.p95 != null && <span className="ml-1 text-xs font-normal text-subtle" title="95th percentile">p95 {Math.round(m.first_audio_ms.p95)}</span>}</td>
                  <td className="tabular px-3 py-1.5 text-right text-muted">{fmtTarget(k, t)}</td>
                  <td className="tabular px-3 py-1.5 text-right text-muted">{b && bench ? fmt(k, b.Hot[k as (typeof BENCH)[number]]) : "–"}</td>
                  <td className="tabular px-3 py-1.5 text-right text-muted">{b && bench ? fmt(k, b.Cold[k as (typeof BENCH)[number]]) : "–"}</td>
                  <td className="py-1.5 pl-3">{s && <StatusPill tone={s === "within" ? "success" : "warning"}>{s === "within" ? "Within" : "Outside"}</StatusPill>}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="text-xs text-muted">
        Target {sourceText(goals)}, within 20%; first audio no slower than 1000 ms.{" "}
        {b ? "Human figures are counted the same way as the bot's (human, same definition)." : "The human benchmark has not been loaded on this server, so the blueprint targets are shown."}
      </p>
      <dl className="grid grid-cols-2 gap-x-6 gap-y-2 sm:grid-cols-3">
        {extra.map(([label, value, key]) => (
          <div key={key} title={d[key]}>
            <dt className="text-xs text-subtle">{label}</dt>
            <dd className="tabular text-sm font-medium">{value}</dd>
          </div>
        ))}
      </dl>
    </Card>
  );
}
