import { useEffect, useMemo, useState } from "react";
import { familyName } from "@/lib/family";
import type { Family, ModelSummary, ModelsApi } from "@/lib/models";
import { newestFirst } from "@/lib/semver";
import { CompareView } from "./CompareView";

// Compare any two versions of one family (releases and experiments), starting from the selected one against the version before it.
export function ComparePane({ api, families, family: initial, selected }: { api: ModelsApi; families: Family[]; family: string; selected: string }) {
  const [family, setFamily] = useState(initial);
  const [models, setModels] = useState<ModelSummary[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [pick, setPick] = useState<{ a: string; b: string } | null>(null);

  useEffect(() => {
    let ok = true;
    setModels(null); setErr(null); setPick(null);
    api.list({ all: true, family, view: "components" }).then((l) => ok && setModels(newestFirst(l.models, (m) => m.version, (m) => m.created_at)), (e: Error) => ok && setErr(e.message));
    return () => { ok = false; };
  }, [api, family]);

  const start = useMemo(() => {
    if (!models || !models.length) return null;
    const rel = models.filter((m) => m.kind === "release");
    const b = models.find((m) => m.version === selected)?.version ?? rel[0]?.version ?? models[0].version;
    const i = rel.findIndex((m) => m.version === b);
    const a = rel[i + 1]?.version ?? rel[i - 1]?.version ?? models.find((m) => m.version !== b)?.version ?? b;
    return { a, b };
  }, [models, selected]);
  const cur = pick ?? start;

  const names = families.length ? families : [{ family: initial, models: 0, current: null }];
  return (
    <div className="space-y-3">
      {err && <p role="alert" className="text-sm text-danger-fg">{err}</p>}
      {!models && !err && <p className="text-sm text-muted">Loading…</p>}
      {models && models.length < 2 && <p className="rounded-card border border-border bg-surface p-4 text-sm text-muted">Needs two versions of {familyName(family)} to compare; there {models.length === 1 ? "is one" : "are none"}.</p>}
      {models && models.length >= 2 && cur && <CompareView api={api} a={cur.a} b={cur.b} family={family} models={models} onPick={(a, b) => setPick({ a, b })} bare lead={names.length > 1 ? (
        <><label htmlFor="cmp-family" className="text-muted">Model</label>
          <select id="cmp-family" value={family} onChange={(e) => setFamily(e.target.value)} className="h-8 rounded-input border border-border bg-surface px-2 text-sm">
            {names.map((f) => <option key={f.family} value={f.family}>{familyName(f.family, f.display_name)}</option>)}
          </select><span className="mx-1 text-subtle" aria-hidden>|</span></>
      ) : undefined} />}
    </div>
  );
}
