import { useEffect, useState } from "react";
import { Button, Drawer, Textarea } from "@/design-system";
import type { ScriptApi } from "@/lib/script";

// Only a stable script can go live (and so be used on calls). Marking one stable is a deliberate step that needs a note saying why it is ready.
export function MarkStableDrawer({ api, target, onClose, onDone }: { api: ScriptApi; target: string | null; onClose: () => void; onDone: (v: string) => void }) {
  const [note, setNote] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { setNote(""); setErr(null); }, [target]);
  const go = async () => {
    if (!target) return;
    setBusy(true); setErr(null);
    try { await api.markStable(target, note.trim()); onDone(target); } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  return (
    <Drawer open={!!target} onClose={onClose} title={`Mark ${target ?? ""} stable`} description="Calls can only use stable scripts."
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button onClick={go} loading={busy} disabled={!note.trim()}>Mark {target} stable</Button></>}>
      <div className="space-y-3">
        <p className="text-sm text-muted">Say what was checked: for example, which calls you listened to or which tests passed. This does not make it live.</p>
        {err && <p role="alert" className="rounded-input bg-danger-bg px-3 py-2 text-sm text-danger-fg">{err}</p>}
        <label className="block text-sm"><span className="mb-1 block font-medium">Note <span className="font-normal text-subtle">(required)</span></span>
          <Textarea value={note} onChange={(e) => setNote(e.target.value)} rows={4} />
        </label>
      </div>
    </Drawer>
  );
}
