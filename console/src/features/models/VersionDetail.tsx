import { useEffect, useState } from "react";
import { ArrowLeft } from "lucide-react";
import { LifecycleBadge } from "@/components/LifecycleBadge";
import { StatusPill } from "@/design-system";
import { cn } from "@/lib/cn";
import { familyName } from "@/lib/family";
import type { BundleComponent, Family, ModelDetail, ModelSummary, ModelsApi } from "@/lib/models";
import { ChangelogView } from "./ChangelogView";
import { ComparePane } from "./ComparePane";
import { Kpis } from "./Kpis";
import { DataPanel, LanguagesPanel, LiveAgreementPanel, PerClassPanel, SunoPanel, WriterPanel } from "./Panels";
import { bumpTone, dateText, plainReason, text } from "./model";

type Tab = "overview" | "components" | "perclass" | "compare";
const Section = ({ title, children }: { title: string; children: React.ReactNode }) => <div className="space-y-2"><h3 className="text-sm font-semibold">{title}</h3>{children}</div>;

// The selected version: who and when, the numbers that matter, then tabs for what's new, the components, per-class results and compare.
export function VersionDetail({ api, model, bundles, families, tab, onTab, onBack }: { api: ModelsApi; model: ModelSummary; bundles: boolean; families: Family[]; tab: Tab; onTab: (t: Tab) => void; onBack: () => void }) {
  const [detail, setDetail] = useState<ModelDetail | null>(null);
  const [err, setErr] = useState<string | null>(null);

  // A bundle's components come with their own summaries on the bundle's detail.
  useEffect(() => {
    setDetail(null); setErr(null);
    if (!bundles) return;
    let ok = true;
    api.detail(model.version, { view: "bundles" }).then((d) => ok && setDetail(d), (e: Error) => ok && setErr(e.message));
    return () => { ok = false; };
  }, [api, bundles, model.version]);

  const comps: BundleComponent[] = bundles ? (detail?.components ?? model.components ?? []) : [];
  const withModel = comps.filter((c): c is BundleComponent & { model: ModelSummary } => !!c.model);
  const lead = bundles ? (withModel.find((c) => c.family === "intent") ?? withModel.find((c) => Object.keys(c.model.benchmarks ?? {}).length) ?? withModel[0])?.model : model;
  const tabs: [Tab, string][] = bundles ? [["overview", "Overview"], ["components", "Components"], ["perclass", "Per-class"], ["compare", "Compare"]] : [["overview", "Overview"], ["perclass", "Per-class"], ["compare", "Compare"]];
  const active = tabs.some(([k]) => k === tab) ? tab : "overview";
  const name = bundles ? (model.family_name ?? "Samvaad") : familyName(model.family, model.display_name);

  return (
    <div className="space-y-8">
      <div>
        <button type="button" onClick={onBack} className="mb-2 inline-flex items-center gap-1.5 text-sm font-medium text-accent hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring lg:hidden"><ArrowLeft className="h-4 w-4" aria-hidden />All versions</button>
        <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
          <h3 className="text-lg font-semibold leading-tight"><span className="text-samvaad">{name}</span> <span className="tabular">{model.version}</span></h3>
          {model.is_current && <StatusPill tone="success" className="normal-case">Current</StatusPill>}
          {model.kind === "experiment" ? <StatusPill tone="warning" className="normal-case">Experiment</StatusPill> : <LifecycleBadge status={model.status} />}
          {model.bump && <StatusPill tone={bumpTone(model.bump)} className="normal-case">{model.bump}</StatusPill>}
          {(model.aliases ?? []).map((a) => <StatusPill key={a} tone="neutral" className="normal-case">{a}</StatusPill>)}
          {(model.origin === "backfilled" || model.status === "backfilled") && <span className="text-xs text-subtle">backfilled</span>}
          <span className="tabular ml-auto text-xs text-subtle">{model.released_at ? "Released" : "Created"} {dateText(model.released_at ?? model.created_at)}{model.git_commit ? ` · ${model.git_commit.slice(0, 7)}` : ""}</span>
        </div>
        {(() => { const r = plainReason(model, name); return r.text ? <p className="mt-1 text-sm" title={r.original ?? undefined}>{r.text}{model.note && model.note !== r.original ? <span className="text-muted"> · {model.note}</span> : null}</p> : null; })()}
      </div>

      {lead ? <Kpis model={lead} metrics={lead.changelog?.metrics ?? model.changelog?.metrics} /> : bundles && !err ? <p className="text-sm text-muted">Loading the numbers…</p> : null}
      {err && <p role="alert" className="text-sm text-danger-fg">{err}</p>}

      <div role="tablist" aria-label="Version sections" className="flex gap-1 overflow-x-auto border-b border-border">
        {tabs.map(([k, label]) => (
          <button key={k} role="tab" type="button" aria-selected={active === k} onClick={() => onTab(k)} className={cn("-mb-px shrink-0 rounded-t-input border-b-2 px-3 py-2 text-sm font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring", active === k ? "border-accent text-accent" : "border-transparent text-muted hover:text-text")}>{label}</button>
        ))}
      </div>

      {active === "overview" && (
        <div className="grid items-start gap-8 xl:grid-cols-[minmax(0,1fr)_340px]">
          <div className="rounded-card border border-border bg-surface p-6 shadow-e-sm"><ChangelogView changelog={model.changelog} releasedAs={model.released_as} /></div>
          <div className="space-y-6">
            {bundles && (
              <section aria-label="Components" className="rounded-card border border-border bg-surface p-6 shadow-e-sm"><h4 className="mb-2 text-[11px] font-semibold uppercase tracking-[0.08em] text-subtle">Components</h4>
                <table className="w-full text-sm"><tbody>
                  {comps.map((c) => (
                    <tr key={`${c.family}@${c.version}`} className="border-t border-border first:border-0 align-top">
                      <td className="py-2 pr-3"><span className="font-medium">{familyName(c.family, c.family_name)}</span> <span className="tabular text-muted">{c.version}</span></td>
                      <td className="py-2 text-right"><LifecycleBadge status={c.status} /></td>
                    </tr>
                  ))}
                  {comps.length === 0 && <tr><td className="py-1.5 text-muted">No components recorded</td></tr>}
                </tbody></table>
              </section>
            )}
            <div className="rounded-card border border-border bg-surface p-6 shadow-e-sm"><LiveAgreementPanel api={api} version={model.version} /></div>
            {lead && <div className="rounded-card border border-border bg-surface p-6 shadow-e-sm"><DataPanel model={lead} /></div>}
            {lead && <div className="rounded-card border border-border bg-surface p-6 shadow-e-sm"><LanguagesPanel model={lead} /></div>}
          </div>
        </div>
      )}

      {active === "components" && bundles && (
        <div className="space-y-6">
          {!detail && !err && <p className="text-sm text-muted">Loading…</p>}
          {withModel.map((c) => (
            <Section key={`${c.family}@${c.version}`} title={`${familyName(c.family, c.family_name)} ${c.version}`}>
              <div className="flex flex-wrap items-center gap-2"><LifecycleBadge status={c.model.status} />{text(c.model.bump_reason) && <span className="text-sm text-muted">{c.model.bump_reason}</span>}</div>
              <div className="grid gap-x-8 gap-y-5 xl:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
                <ChangelogView changelog={c.model.changelog} releasedAs={c.model.released_as} />
                <div className="space-y-5">{c.family === "reply-writer" ? <WriterPanel record={(c.model as { record?: unknown }).record} /> : c.family === "suno" ? <SunoPanel record={(c.model as { record?: unknown }).record} /> : <><DataPanel model={c.model} /><LanguagesPanel model={c.model} /></>}</div>
              </div>
            </Section>
          ))}
        </div>
      )}

      {active === "perclass" && (bundles
        ? <div className="space-y-6">{!detail && !err && <p className="text-sm text-muted">Loading…</p>}{withModel.filter((c) => c.family !== "reply-writer" && c.family !== "suno").map((c) => <Section key={`${c.family}@${c.version}`} title={`${familyName(c.family, c.family_name)} ${c.version}`}><PerClassPanel api={api} model={c.model} /></Section>)}</div>
        : <PerClassPanel api={api} model={model} />)}

      {active === "compare" && <ComparePane api={api} families={families} family={bundles ? "intent" : (model.family ?? "intent")} selected={bundles ? (lead?.version ?? "") : model.version} />}
    </div>
  );
}
