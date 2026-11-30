import { ArrowDown, ArrowUp } from "lucide-react";
import { StatusPill, type Tone } from "@/design-system";
import { cn } from "@/lib/cn";
import type { Changelog, MetricChange } from "@/lib/models";
import { familyName } from "@/lib/family";
import { DASH, deltaText, deltaTone, numText, pctText, text } from "./model";

const arr = (v: unknown): string[] => (Array.isArray(v) ? v.map((x) => text(x)).filter((x): x is string => !!x) : []);
const Label = ({ children }: { children: string }) => <h5 className="text-[11px] font-medium uppercase tracking-wide text-subtle">{children}</h5>;

// A metric change with an arrow: green up, red down, grey for no change.
function Delta({ d }: { d: number | null | undefined }) {
  const tone = deltaTone(d);
  const Icon = d != null && d > 0.0005 ? ArrowUp : d != null && d < -0.0005 ? ArrowDown : null;
  return <StatusPill tone={tone} className="normal-case tabular">{Icon && <Icon className="h-3 w-3" aria-hidden />}{deltaText(d)}</StatusPill>;
}

export function MetricRows({ metrics }: { metrics: Record<string, MetricChange> | null | undefined }) {
  const rows = Object.entries(metrics && typeof metrics === "object" ? metrics : {});
  if (!rows.length) return null;
  return (
    <ul className="space-y-1">
      {rows.map(([name, x]) => (
        <li key={name} className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
          <span className="min-w-0">{text(x?.text) ?? `${text(x?.label) ?? name}: ${pctText(x?.from)} → ${pctText(x?.to)}`}</span>
          <Delta d={x?.delta ?? (x?.from != null && x?.to != null ? x.to - x.from : null)} />
        </li>
      ))}
    </ul>
  );
}

const VERDICT: Record<string, { label: string; tone: Tone }> = {
  kept: { label: "Kept", tone: "success" }, promoted: { label: "Promoted", tone: "info" }, discarded: { label: "Discarded", tone: "neutral" }, pending: { label: "Pending", tone: "warning" },
};

export const isExperimentLog = (c: Changelog | null | undefined) => !!c && (c.hypothesis != null || c.variant != null || c.verdict != null || c.result != null);

// "What was tested" for an experiment: the question, the variant, the result against its baseline, and what was decided.
function Tested({ c, releasedAs }: { c: Changelog; releasedAs?: string | null }) {
  const v = c.verdict ? VERDICT[String(c.verdict).toLowerCase()] ?? { label: String(c.verdict), tone: "neutral" as Tone } : null;
  return (
    <section aria-label="What was tested" className="space-y-2">
      <div className="flex flex-wrap items-center gap-2"><h4 className="text-xs font-medium uppercase tracking-wide text-subtle">What was tested</h4>{v && <StatusPill tone={v.tone} className="normal-case">{v.label}</StatusPill>}{releasedAs && <span className="tabular text-xs text-subtle">released as {releasedAs}</span>}</div>
      <dl className="space-y-1.5 text-sm">
        <div><dt className="text-xs text-muted">Hypothesis</dt><dd>{text(c.hypothesis) ?? DASH}</dd></div>
        <div><dt className="text-xs text-muted">Variant</dt><dd>{text(c.variant) ?? DASH}</dd></div>
        <div>
          <dt className="text-xs text-muted">Result{c.result?.baseline ? <> vs <span className="tabular">{c.result.baseline}</span></> : ""}</dt>
          <dd className="space-y-1">
            {c.result && Object.keys(c.result.metrics ?? {}).length ? <MetricRows metrics={c.result.metrics} /> : <span>{text(c.result?.text) ?? DASH}</span>}
          </dd>
        </div>
        {text(c.notes) && <div><dt className="text-xs text-muted">Notes</dt><dd className="text-muted">{text(c.notes)}</dd></div>}
      </dl>
    </section>
  );
}

// "What's new" for a release: the summary and the score changes up front; data, features, labels, fixes and what is not recorded under More.
function New({ c }: { c: Changelog }) {
  const features = arr(c.features), fixes = arr(c.fixes), added = arr(c.labels?.added), removed = arr(c.labels?.removed), unknowns = arr(c.unknowns);
  const sources = Object.entries(c.data?.by_source && typeof c.data.by_source === "object" ? c.data.by_source : {});
  const changed = Array.isArray(c.components_changed) ? c.components_changed.filter((x) => x && typeof x === "object") : [];
  const hasData = c.data && (c.data.added != null || c.data.removed != null || c.data.note);
  const more = hasData || features.length || fixes.length || added.length || removed.length || text(c.notes) || unknowns.length;
  return (
    <section aria-label="What's new" className="space-y-2">
      <h4 className="text-xs font-medium uppercase tracking-wide text-subtle">What's new</h4>
      {text(c.summary) && <p className="text-sm">{text(c.summary)}</p>}
      {changed.length > 0 && (
        <ul className="space-y-1.5" aria-label="Components changed">
          {changed.map((x, i) => (
            <li key={i} className="text-sm"><span className="font-medium">{familyName(x.family, x.family_name)}</span> <span className="tabular text-muted">{text(x.from) ?? "new"} → {text(x.to) ?? DASH}</span>{text(x.summary) && <p className="text-xs text-muted">{text(x.summary)}</p>}</li>
          ))}
        </ul>
      )}
      <MetricRows metrics={c.metrics} />
      {!text(c.summary) && !changed.length && !Object.keys(c.metrics ?? {}).length && !more && <p className="text-sm text-muted">{DASH}</p>}
      {more ? (
        <details className="group">
          <summary className="cursor-pointer text-xs font-medium text-accent">More</summary>
          <div className="mt-2 space-y-3">
            {hasData && (
              <div><Label>Data</Label>
                <p className="tabular text-sm">{c.data?.added != null ? `+${numText(c.data.added)} rows added` : DASH}{c.data?.removed != null ? ` · ${numText(c.data.removed)} removed` : ""}</p>
                {sources.length > 0 && <p className="text-xs text-subtle">{sources.map(([k, s]) => `${k} +${numText(s?.added ?? 0)} −${numText(s?.removed ?? 0)} (${numText(s?.kept ?? 0)} kept)`).join(" · ")}</p>}
                {text(c.data?.note) && <p className="text-xs text-muted">{text(c.data?.note)}</p>}
              </div>
            )}
            {features.length > 0 && <div><Label>Features</Label><ul className="list-disc pl-5 text-sm">{features.map((f) => <li key={f}>{f}</li>)}</ul></div>}
            {(added.length > 0 || removed.length > 0) && (
              <div><Label>Labels</Label><p className="mt-0.5 flex flex-wrap gap-1.5">
                {added.map((l) => <StatusPill key={`+${l}`} tone="success" className="normal-case">+ {l}</StatusPill>)}
                {removed.map((l) => <StatusPill key={`-${l}`} tone="danger" className="normal-case">− {l}</StatusPill>)}</p></div>
            )}
            {fixes.length > 0 && <div><Label>Fixes</Label><ul className="list-disc pl-5 text-sm">{fixes.map((f) => <li key={f}>{f}</li>)}</ul></div>}
            {text(c.notes) && <div><Label>Notes</Label><p className="text-sm text-muted">{text(c.notes)}</p></div>}
            {unknowns.length > 0 && <div><Label>Not recorded</Label><ul className={cn("list-disc pl-5 text-sm text-warning-fg")}>{unknowns.map((f) => <li key={f}>{f}</li>)}</ul></div>}
          </div>
        </details>
      ) : null}
    </section>
  );
}

export function ChangelogView({ changelog, releasedAs }: { changelog: Changelog | null | undefined; releasedAs?: string | null }) {
  if (!changelog || typeof changelog !== "object") return <p className="text-sm text-muted">No changelog recorded.</p>;
  return isExperimentLog(changelog) ? <Tested c={changelog} releasedAs={releasedAs} /> : <New c={changelog} />;
}
