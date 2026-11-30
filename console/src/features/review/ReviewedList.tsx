import { useCallback, useEffect, useState } from "react";
import { Undo2 } from "lucide-react";
import { Button, Card, Skeleton, StatusPill } from "@/design-system";
import { formatTime } from "@/lib/format";
import type { ObjectionsApi, ReviewedItem } from "@/lib/objections";
import { sourceLabel, typeLabel } from "../objections/model";
import { canUndo } from "./save";

// "3 h ago", "yesterday 18:40": enough to tell recent decisions apart.
export function ago(iso: string, nowMs: number): string {
  const t = Date.parse(iso);
  if (!Number.isFinite(t)) return iso;
  const mins = Math.max(0, Math.round((nowMs - t) / 60000));
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins} min ago`;
  if (mins < 24 * 60) return `${Math.round(mins / 60)} h ago`;
  return formatTime(t / 1000);
}

// A suggestion closed because the bot already knew it: the server says "Already known as <label> (<id>)". Nothing to undo.
const known = (r: { merged_into?: string | null; reason?: string | null }): string | null =>
  r.merged_into || r.reason?.startsWith("Already known as") ? (r.reason ?? "Already known").replace(/\s*\([^)]*\)\s*$/, "") : null;

// Past decisions, newest first: what was decided, by whom and when. Undo (put it back in "To review") works for
// 24 hours after the decision.
export function ReviewedList({ api, onChanged }: { api: ObjectionsApi; onChanged: () => void }) {
  const [items, setItems] = useState<ReviewedItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const load = useCallback(() => { api.reviewed().then(setItems, (e: Error) => setError(e.message)); }, [api]);
  useEffect(load, [load]);
  const now = Date.now();

  const undo = async (id: string) => {
    setBusy(id);
    setError(null);
    try {
      await api.update(id, { status: "suggested" });
      setItems((list) => (list ? list.filter((x) => x.id !== id) : list));
      onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  if (error && !items) return <p role="alert" className="text-sm text-danger-fg">Could not load past decisions: {error}</p>;
  if (items === null) return <div className="space-y-2" aria-busy="true"><Skeleton className="h-16 w-full" /><Skeleton className="h-16 w-full" /></div>;
  if (items.length === 0) return <Card className="px-6 py-10 text-center"><p className="text-sm font-medium text-text">Nothing reviewed yet</p><p className="mt-1 text-sm text-muted">Lessons you save or reject show up here, and can be undone for a day.</p></Card>;

  return (
    <div className="space-y-3">
      {error && <p role="alert" className="text-sm text-danger-fg">{error}</p>}
      <ul className="space-y-2">
        {items.map((r) => (
          <li key={r.id}>
            <Card className="flex flex-wrap items-start gap-x-4 gap-y-2 p-3">
              <div className="min-w-0 flex-1 space-y-1.5">
                <div className="flex flex-wrap items-center gap-1.5">
                  <StatusPill tone={r.decision === "approved" ? "success" : "neutral"} className="normal-case">{known(r) ? "Already known" : r.decision === "approved" ? "Approved" : "Rejected"}</StatusPill>
                  <StatusPill tone="info" className="normal-case">{typeLabel(r.type)}</StatusPill>
                  <StatusPill tone="neutral" className="normal-case">{r.kind === "negative" ? "Look-alike" : r.kind === "rebuttal" ? "Answer" : r.kind === "reassure" ? "Reassurance" : "Example"}</StatusPill>
                  <span className="text-xs text-subtle">{sourceLabel(r)}</span>
                </div>
                <p className="break-words text-sm text-text">{r.text}</p>
                <p className="text-xs text-muted">
                  {known(r) ? <>{known(r)}. </> : <>{r.decision === "approved" ? "Approved" : "Rejected"} </>}{r.reviewed_by ? <>by <span className="font-medium text-text">{r.reviewed_by}</span> </> : null}
                  <span className="tabular" title={r.reviewed_at}>{ago(r.reviewed_at, now)}</span>
                </p>
              </div>
              {known(r) ? null : canUndo(r.reviewed_at, now) ? (
                <Button size="sm" variant="secondary" loading={busy === r.id} disabled={busy !== null} onClick={() => void undo(r.id)} title="Put it back in To review"><Undo2 className="h-3.5 w-3.5" />Undo</Button>
              ) : (
                <span className="text-xs text-subtle" title="Decisions can be undone for 24 hours">Past the 24 h undo window</span>
              )}
            </Card>
          </li>
        ))}
      </ul>
    </div>
  );
}
