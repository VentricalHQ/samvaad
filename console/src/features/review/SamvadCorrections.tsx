import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Button, ErrorState } from "@/design-system";
import { labelName } from "@/features/gold/model";
import { lineName } from "@/lib/lineNames";
import { type Correction, getCorrectionsApi } from "@/lib/samvadCorrections";

const BY_KEY = "voice.script.author";
const who = () => { try { return localStorage.getItem(BY_KEY) || "console"; } catch { return "console"; } };

// What people said Samvaad got wrong on past calls. Approving one is what lets it train Samvaad; rejecting drops it.
export function SamvadCorrections({ onCount }: { onCount?: (n: number) => void }) {
  const api = useMemo(getCorrectionsApi, []);
  const [rows, setRows] = useState<Correction[] | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const load = useCallback(() => { setError(null); api.pending().then((r) => { setRows(r); onCount?.(r.length); }, (e: Error) => setError(e)); }, [api, onCount]);
  useEffect(load, [load]);
  const decide = async (c: Correction, status: "approved" | "rejected") => {
    setBusy(c.id);
    try { await api.decide(c.id, status, who()); setRows((r) => { const n = (r ?? []).filter((x) => x.id !== c.id); onCount?.(n.length); return n; }); } catch (e) { setError(e as Error); } finally { setBusy(null); }
  };
  if (error) return <ErrorState error={error} onRetry={load} />;
  if (!rows) return <div className="h-24 animate-pulse rounded-card border border-border bg-surface" aria-busy="true" aria-label="Loading the corrections" />;
  if (rows.length === 0) return <p className="rounded-card border border-border bg-surface p-4 text-sm text-muted">No corrections are waiting. Use “Samvaad was wrong…” on a call in History to add one.</p>;
  return (
    <ul className="divide-y divide-border rounded-card border border-border bg-surface" aria-label="Samvaad corrections">
      {rows.map((c) => (
        <li key={c.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 text-sm">
          <div className="min-w-0 flex-1">
            <p>
              {c.kind === "move"
                ? <>The bot said <span className="font-medium">{lineName(c.bot_line)}</span>, Samvaad would say <span className="font-medium">{lineName(c.samvad_line)}</span>, the right move: <span className="font-semibold">{lineName(c.right_line)}</span></>
                : <>Samvaad misread a customer line. The right label: <span className="font-semibold">{labelName(c.right_label ?? "?")}</span></>}
            </p>
            <p className="mt-0.5 text-xs text-muted">
              {c.call_id && <Link to={`/history/${encodeURIComponent(c.call_id)}${c.turn_index != null ? `?turn=${c.turn_index}` : ""}`} className="text-accent hover:underline">{c.lead_name ?? c.call_id}</Link>}
              {c.by && <> · by {c.by}</>}{c.note && <> · “{c.note}”</>}
            </p>
          </div>
          <div className="flex gap-2">
            <Button size="sm" variant="ghost" disabled={busy === c.id} onClick={() => void decide(c, "rejected")}>Reject</Button>
            <Button size="sm" loading={busy === c.id} onClick={() => void decide(c, "approved")}>Approve</Button>
          </div>
        </li>
      ))}
    </ul>
  );
}
