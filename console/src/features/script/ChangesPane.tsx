import { useEffect, useState } from "react";
import type { Diff, ScriptApi, VersionMeta } from "@/lib/script";
import { DiffView } from "./DiffView";

// What changed in a version, line by line, against the version before it (or against any other one).
export function ChangesPane({ api, version, versions }: { api: ScriptApi; version: VersionMeta; versions: VersionMeta[] }) {
  const [base, setBase] = useState(version.parent ?? versions.find((v) => v.version !== version.version)?.version ?? "");
  const [diff, setDiff] = useState<Diff | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { setBase(version.parent ?? versions.find((v) => v.version !== version.version)?.version ?? ""); }, [version.version, version.parent, versions]);
  useEffect(() => {
    setDiff(null); setErr(null);
    if (!base || base === version.version) return;
    let ok = true;
    api.diff(base, version.version).then((d) => ok && setDiff(d), (e: Error) => ok && setErr(e.message));
    return () => { ok = false; };
  }, [api, base, version.version]);
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <label htmlFor="diff-base" className="text-muted">Compare {version.version} with</label>
        <select id="diff-base" value={base} onChange={(e) => setBase(e.target.value)} className="tabular h-8 rounded-input border border-border bg-surface px-2">
          {versions.filter((v) => v.version !== version.version).map((v) => <option key={v.version} value={v.version}>{v.version}{v.is_live ? " (live)" : ""}{v.version === version.parent ? " (before it)" : ""}</option>)}
        </select>
      </div>
      {!base && <p className="text-sm text-muted">This is the only version, so there is nothing to compare with.</p>}
      {err && <p role="alert" className="text-sm text-danger-fg">{err}</p>}
      {base && !diff && !err && <p className="text-sm text-muted">Loading…</p>}
      {diff && <DiffView diff={diff} />}
    </div>
  );
}
