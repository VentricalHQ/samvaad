import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Boxes } from "lucide-react";
import { Link } from "react-router-dom";
import { Cpu } from "lucide-react";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { StateBanner } from "@/components/StateBanner";
import { buttonVariants } from "@/design-system";
import { getGoldApi } from "@/lib/goldApi";
import type { GoldProgress } from "@/lib/gold";
import { MasterDetail } from "@/components/MasterDetail";
import { PageHeader } from "@/components/PageHeader";
import { Switch } from "@/components/Switch";
import { cn } from "@/lib/cn";
import { familyName } from "@/lib/family";
import type { Family, ModelList } from "@/lib/models";
import { getModelsApi } from "@/lib/modelsApi";
import { newestFirst } from "@/lib/semver";
import { useMedia } from "@/lib/useMedia";
import { VersionDetail } from "./VersionDetail";
import { VersionList } from "./VersionList";
import { isStable } from "./model";

type Tab = "overview" | "components" | "perclass" | "compare";

// Samvaad releases as one product (an intent model + a chooser), newest first on the left; the selected version on the right.
// "Components" switches to the per-family view, with experiments.
export function ModelsPage() {
  const api = useMemo(getModelsApi, []);
  const [params, setParams] = useSearchParams();
  const wantComponents = params.get("view") === "components";
  const all = params.get("experiments") === "1";
  const stableOnly = params.get("stable") === "1";
  const family = params.get("family") ?? undefined; // none: the server's default (intent)
  const tab = (params.get("tab") as Tab | null) ?? "overview";
  const desktop = useMedia("(min-width: 1024px)");
  const [families, setFamilies] = useState<Family[]>([]);
  const [list, setList] = useState<ModelList | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [gold, setGold] = useState<GoldProgress | null>(null);
  useEffect(() => { getGoldApi().progress().then(setGold, () => setGold(null)); }, []);

  useEffect(() => { api.families().then(setFamilies, () => setFamilies([])); }, [api]);
  useEffect(() => {
    setError(null);
    setList(null);
    api.list(wantComponents ? { all, family, view: "components" } : { view: "bundles" }).then(setList, (e: Error) => setError(e.message));
  }, [api, wantComponents, all, family]);

  const go = (patch: Record<string, string | null>) => setParams((p) => { const n = new URLSearchParams(p); for (const [k, v] of Object.entries(patch)) v === null ? n.delete(k) : n.set(k, v); return n; }, { replace: true });
  // An older server has no bundles: asking for them gets the one family it has, which is shown as components.
  const bundles = list?.view === "bundles";
  const canSwitch = list?.view === "bundles" || list?.view === "components";
  const components = !bundles;
  const sorted = useMemo(() => newestFirst(list?.models ?? [], (m) => m.version, (m) => m.created_at), [list]);
  const items = useMemo(() => (stableOnly ? sorted.filter((m) => isStable(m.status)) : sorted), [sorted, stableOnly]);

  // The selection lives in the URL (?v=). On desktop the first one is open by default; on a phone the list comes first.
  const picked = params.get("v");
  const chosen = items.find((m) => m.version === picked) ?? null;
  const open = chosen ?? (desktop ? (items.find((m) => m.is_current) ?? items[0] ?? null) : null);

  if (error && !list) return <div className="mx-auto max-w-[1600px] p-6"><p role="alert" className="rounded-card border border-danger-fg/30 bg-danger-bg p-4 text-sm text-danger-fg">Could not load the models: {error}</p></div>;

  const header = (
    <PageHeader
      title="Models"
      description={bundles ? "Samvaad releases: what changed, how each scored, and what was tested." : `${familyName(list?.family ?? family)} versions and experiments.`}
      actions={<>
        <Switch on={stableOnly} onChange={(v) => go({ stable: v ? "1" : null })} label="Stable only" />
        {canSwitch && <Switch on={components} onChange={(v) => go({ view: v ? "components" : null, v: null, tab: null, experiments: null, family: null })} label="Components" />}
        {components && <Switch on={all} onChange={(v) => go({ experiments: v ? "1" : null })} label="Show experiments" hint={!all && list?.experiments_hidden ? `${list.experiments_hidden} hidden` : undefined} />}
      </>}
    >
      {api.isMock && <p role="status" className="mb-3 rounded-input border border-warning-fg/30 bg-warning-bg px-3 py-1.5 text-xs text-warning-fg">Mock data: a built-in fake registry, not the server. Open <code>/models?mock=0</code> for the real one.</p>}
      {list?.current && (() => {
        const cur = sorted.find((m) => m.is_current);
        const goldLeft = gold && !gold.active ? Math.max(0, gold.target - gold.confirmed) : null;
        return (
          <StateBanner icon={Cpu} tone={cur?.status === "stable" ? "success" : "info"}
            title={<>{bundles ? "Samvaad" : familyName(list.family ?? family)} <span className="tabular">{list.current}</span> is current{cur?.status ? ` (${cur.status})` : ""}</>}
            detail={goldLeft != null ? `Scores are on real calls only. ${goldLeft} more gold lines to label before the gold check can run.` : gold?.active ? "The gold check is active: its scores are in each version below." : "Pick a version to see what changed and how it scored."}
            action={goldLeft != null ? <Link to="/gold" className={buttonVariants({ variant: "sun", size: "md" })}>Label the gold set</Link> : undefined} />
        );
      })()}
    </PageHeader>
  );

  const left = (
    <div className="space-y-3">
      {components && families.length > 1 && (
        <div role="tablist" aria-label="Model family" className="flex gap-1 border-b border-border">
          {families.map((f) => {
            const on = (family ?? families[0].family) === f.family;
            return <button key={f.family} role="tab" type="button" aria-selected={on} onClick={() => go({ family: f.family === families[0].family ? null : f.family, v: null })} className={cn("-mb-px shrink-0 rounded-t-input border-b-2 px-2.5 py-1.5 text-sm font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring", on ? "border-accent text-accent" : "border-transparent text-muted hover:text-text")}>{familyName(f.family, f.display_name)} <span className="tabular text-xs text-subtle">{f.models}</span></button>;
          })}
        </div>
      )}
      {!list ? <p className="text-sm text-muted">Loading the models…</p> : (
        <VersionList items={items} selected={open?.version ?? null} onSelect={(v) => go({ v, tab: null })} name={(m) => (bundles ? (m.family_name ?? "Samvaad") : familyName(m.family, m.display_name))}
          empty={stableOnly && sorted.length > 0 ? "No stable versions yet. Turn off “Stable only” to see the others." : bundles ? "No Samvaad releases are recorded on this server yet." : `No ${familyName(list.family ?? family)} releases are recorded on this server yet.`} />
      )}
      {bundles && canSwitch && list && items.length > 0 && (
        <button type="button" onClick={() => go({ view: "components", v: null, tab: null })} className="px-1 text-xs text-muted hover:text-accent hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">Older component versions →</button>
      )}
    </div>
  );

  return (
    <MasterDetail
      header={header}
      list={left}
      selected={!!open}
      listWidth={260}
      detail={open && <ErrorBoundary key={`${open.family}@${open.version}`} compact label={`Version ${open.version}`}><VersionDetail api={api} model={open} bundles={bundles} families={families} tab={tab} onTab={(t) => go({ tab: t === "overview" ? null : t })} onBack={() => go({ v: null, tab: null })} /></ErrorBoundary>}
      empty={<div className="flex h-full min-h-[320px] flex-col items-center justify-center rounded-card border border-dashed border-border bg-surface px-6 py-16 text-center"><Boxes className="mb-3 h-7 w-7 text-subtle" aria-hidden /><p className="text-sm font-medium">Select a version</p><p className="mt-1 max-w-sm text-sm text-muted">Pick one on the left to see how it scored, what changed and what was tested.</p></div>}
    />
  );
}
