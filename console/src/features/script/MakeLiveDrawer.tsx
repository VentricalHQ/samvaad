import { useEffect, useState } from "react";
import { Button, Drawer } from "@/design-system";
import type { Diff, ScriptApi } from "@/lib/script";
import { DiffView } from "./DiffView";

// Going live is its own step: see what changes against what is live now, then confirm.
export function MakeLiveDrawer({ api, live, target, rollback, onClose, onDone }: { api: ScriptApi; live: string; target: string | null; rollback: boolean; onClose: () => void; onDone: (v: string) => void }) {
  const [diff, setDiff] = useState<Diff | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setDiff(null); setErr(null);
    if (target) api.diff(live, target).then(setDiff, (e: Error) => setErr(e.message));
  }, [api, live, target]);

  const go = async () => {
    if (!target) return;
    setBusy(true); setErr(null);
    try { await api.makeLive(target, rollback); onDone(target); } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  const verb = rollback ? "Roll back to" : "Make live:";
  return (
    <Drawer
      open={!!target}
      onClose={onClose}
      width="lg"
      title={`${verb} ${target ?? ""}`}
      description={`Live now: ${live}`}
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button onClick={go} loading={busy} disabled={!diff}>{rollback ? `Roll back to ${target}` : `Make ${target} live`}</Button></>}
    >
      <p className="mb-4 text-sm text-muted">New calls will use {target}. A call already in progress keeps the version it started with.{rollback && " This goes back to an older version."}</p>
      {err && <p role="alert" className="mb-3 rounded-input bg-danger-bg px-3 py-2 text-sm text-danger-fg">{err}</p>}
      {!diff && !err && <p className="text-sm text-muted">Loading the changes…</p>}
      {diff && <DiffView diff={diff} />}
    </Drawer>
  );
}
