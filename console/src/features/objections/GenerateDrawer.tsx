import { useEffect, useRef, useState } from "react";
import { Sparkles } from "lucide-react";
import { Button, Drawer } from "@/design-system";
import type { ObjEntry, ObjectionsApi, ObjKind } from "@/lib/objections";
import { formatInr, tabsFor, typeLabel } from "./model";

const COUNTS = [3, 5, 8, 10];
const selectClass = "h-9 w-full rounded-input border border-border bg-surface px-3 text-sm text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60 disabled:opacity-50";

// "Generate suggestions": pick a type, a kind and how many; the estimated cost is shown BEFORE anything runs.
// Results are saved as Suggested and land in the Review inbox.
export function GenerateDrawer({
  api, open, onClose, types, initialType, onAdded, onOpenInbox,
}: {
  api: ObjectionsApi;
  open: boolean;
  onClose: () => void;
  types: string[];
  initialType: string;
  onAdded: (items: ObjEntry[]) => void;
  onOpenInbox: () => void;
}) {
  const [type, setType] = useState(initialType);
  const [kind, setKind] = useState<ObjKind>("example");
  const [n, setN] = useState(5);
  const [estimate, setEstimate] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<{ added: number; rejected: number; cost: number } | null>(null);
  const latest = useRef(0);

  // The server writes suggestions for the nine objections only (not the Q&A topics), so `types` is just those.
  // Start from where the operator is each time the drawer opens.
  useEffect(() => { if (open) { setType(initialType); setDone(null); setError(null); } }, [open, initialType]);
  const kinds = tabsFor(type);
  useEffect(() => { if (!kinds.some((k) => k.kind === kind)) setKind(kinds[0].kind); }, [type]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!open) return;
    const id = ++latest.current;
    setEstimate(null);
    api.estimateSuggest({ type, kind, n }).then(
      (r) => { if (id === latest.current) setEstimate(r.estimate_inr); },
      (e: Error) => { if (id === latest.current) setError(e.message); },
    );
  }, [open, type, kind, n, api]);

  const run = async () => {
    setBusy(true);
    setError(null);
    try {
      const res = await api.suggest({ type, kind, n });
      onAdded(res.items);
      setDone({ added: res.items.length, rejected: res.rejected ?? 0, cost: res.cost_inr });
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Drawer open={open} title="Generate suggestions" description="The AI drafts entries; you approve the good ones" onClose={onClose}>
      {done ? (
        <div className="space-y-3 text-sm">
          <p className="font-medium text-text">{done.added === 0 ? "Nothing new to add" : `${done.added} added as Suggested`}</p>
          {done.rejected > 0 && <p className="text-xs text-muted">{done.rejected} left out (already there, or failed the claim check).</p>}
          <p className="text-xs text-subtle">Cost {formatInr(done.cost)}. Review each one and approve it before the bot can use it.</p>
          <div className="flex gap-2">
            <Button onClick={() => { onClose(); onOpenInbox(); }}>Review the suggestions</Button>
            <Button variant="secondary" onClick={() => setDone(null)}>Generate more</Button>
          </div>
        </div>
      ) : (
        <div className="space-y-4">
          <label className="block space-y-1.5">
            <span className="block text-xs font-medium text-muted">Objection or topic</span>
            <select value={type} onChange={(e) => setType(e.target.value)} disabled={busy} className={selectClass}>
              {types.map((t) => <option key={t} value={t}>{typeLabel(t)}</option>)}
            </select>
          </label>
          <label className="block space-y-1.5">
            <span className="block text-xs font-medium text-muted">What to write</span>
            <select value={kind} onChange={(e) => setKind(e.target.value as ObjKind)} disabled={busy} className={selectClass}>
              {kinds.map((k) => <option key={k.kind} value={k.kind}>{k.title}</option>)}
            </select>
          </label>
          <label className="block space-y-1.5">
            <span className="block text-xs font-medium text-muted">How many?</span>
            <select value={n} onChange={(e) => setN(Number(e.target.value))} disabled={busy} className={selectClass}>
              {COUNTS.map((c) => <option key={c} value={c}>{c} suggestions</option>)}
            </select>
          </label>
          <p className="text-sm text-text" aria-live="polite">
            Estimated cost: <span className="tabular font-medium">{estimate === null ? (error ? "unavailable" : "…") : `≈ ${formatInr(estimate)}`}</span>
          </p>
          <p className="text-xs text-subtle">Nothing is spent until you press Generate.</p>
          {error && <p role="alert" className="text-xs text-danger-fg">{error}</p>}
          <Button loading={busy} disabled={estimate === null} onClick={() => void run()}><Sparkles className="h-4 w-4" />Generate</Button>
        </div>
      )}
    </Drawer>
  );
}
