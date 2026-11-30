import { useState } from "react";
import { Trash2 } from "lucide-react";
import { Button } from "@/design-system";

// A delete that asks first, in place (no modal). `explain` says exactly what goes away.
export function DeleteInline({ label = "Delete", explain, onConfirm }: { label?: string; explain: string; onConfirm: () => Promise<unknown> }) {
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const go = async () => {
    setBusy(true);
    setError(null);
    try { await onConfirm(); } catch (e) { setError(e instanceof Error ? e.message : String(e)); setBusy(false); }
  };
  if (!asking) {
    return (
      <Button size="sm" variant="secondary" onClick={() => setAsking(true)}><Trash2 className="h-3.5 w-3.5" />{label}</Button>
    );
  }
  return (
    <div role="alert" className="max-w-sm space-y-2 rounded-input border border-danger-fg/30 bg-danger-bg/40 p-3 text-xs">
      <p className="text-danger-fg">{explain}</p>
      <div className="flex gap-2">
        <Button size="sm" variant="danger" loading={busy} onClick={() => void go()}>{label}</Button>
        <Button size="sm" variant="secondary" disabled={busy} onClick={() => { setAsking(false); setError(null); }}>Keep</Button>
      </div>
      {error && <p className="text-danger-fg">{error}</p>}
    </div>
  );
}
