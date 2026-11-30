import { useEffect, useMemo, useState } from "react";
import { Check, X } from "lucide-react";
import { Button, Card, Skeleton, StatusPill } from "@/design-system";
import { formatInr, KINDS, typeLabel } from "@/features/objections/model";
import { formatTime, humanize } from "@/lib/format";
import { getObjectionsApi } from "@/lib/objectionsApi";
import type { CallLearning, LearningRun, ObjEntry } from "@/lib/objections";
import type { SavedCall } from "@/lib/types";
import { momentsFromTurns } from "./model";

const kindTitle = (k: string) => KINDS.find((x) => x.kind === k)?.title ?? (k === "rebuttal" ? "Answer" : "Customer questions");
const OUTCOME = { recovered: ["success", "Recovered"], booked: ["success", "Booked"], lost: ["danger", "Lost"] } as const;

export function Suggestion({ e, onApprove, onReject }: { e: ObjEntry; onApprove: () => Promise<unknown>; onReject: () => Promise<unknown> }) {
  const [busy, setBusy] = useState<"approve" | "reject" | null>(null);
  const [confirm, setConfirm] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = async (kind: "approve" | "reject", fn: () => Promise<unknown>) => {
    setBusy(kind);
    setError(null);
    try { await fn(); } catch (x) { setError(x instanceof Error ? x.message : String(x)); setBusy(null); }
  };
  const suggested = e.status === "suggested";
  return (
    <li className="space-y-2 py-3">
      <div className="flex flex-wrap items-center gap-1.5">
        <StatusPill tone="info" className="normal-case">{typeLabel(e.type)}</StatusPill>
        <StatusPill tone="neutral" className="normal-case">{kindTitle(e.kind)}</StatusPill>
        <StatusPill tone={suggested ? "warning" : "success"} className="normal-case">{suggested ? "Suggested" : "Approved"}</StatusPill>
      </div>
      <p className="break-words text-sm font-medium text-text">{e.text}</p>
      {e.reason && <p className="text-sm text-muted"><span className="font-medium text-text">Why: </span>{e.reason}</p>}
      {error && <p role="alert" className="text-xs text-danger-fg">{error}</p>}
      {suggested && (confirm ? (
        <span role="alert" className="flex flex-wrap items-center gap-2 text-xs">
          <span className="text-danger-fg">Reject this suggestion?</span>
          <Button size="sm" variant="danger" loading={busy === "reject"} onClick={() => void run("reject", onReject)}>Reject</Button>
          <Button size="sm" variant="secondary" disabled={busy !== null} onClick={() => setConfirm(false)}>Keep</Button>
        </span>
      ) : (
        <div className="flex gap-2">
          <Button size="sm" loading={busy === "approve"} disabled={busy !== null} onClick={() => void run("approve", onApprove)}><Check className="h-3.5 w-3.5" />Approve</Button>
          <Button size="sm" variant="ghost" disabled={busy !== null} onClick={() => setConfirm(true)}><X className="h-3.5 w-3.5" />Reject</Button>
        </div>
      ))}
    </li>
  );
}

// What this call taught the library: the suggestions the review wrote (approve or reject them here), each
// objection or question moment with the rebuttal that was used and how it went, and what the review cost.
export function LearningTab({ call }: { call: SavedCall }) {
  const api = useMemo(() => getObjectionsApi(), []);
  const [entries, setEntries] = useState<ObjEntry[] | null>(null);
  const [learning, setLearning] = useState<CallLearning | null | undefined>(undefined); // undefined: loading; null: not available
  const [run, setRun] = useState<LearningRun | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = () => {
    setError(null);
    // Ask the server for this call's entries, and also keep only those, in case it ignores the filter (older servers).
    api.list({ call_id: call.call_id }).then((lib) => setEntries(lib.items.filter((i) => i.call_id === call.call_id)), (e: Error) => setError(e.message));
    api.callLearning(call.call_id).then(setLearning, () => setLearning(null));
    api.runs().then((r) => setRun(r.find((x) => x.call_id === call.call_id) ?? null), () => setRun(null));
  };
  useEffect(load, [call.call_id]); // eslint-disable-line react-hooks/exhaustive-deps

  const patch = async (id: string, status: "approved" | "rejected") => {
    const e = await api.update(id, { status });
    setEntries((list) => (list ? (status === "rejected" ? list.filter((x) => x.id !== id) : list.map((x) => (x.id === id ? e : x))) : list));
  };

  const derived = useMemo(() => momentsFromTurns(call.turns), [call]);
  const instances = learning
    ? learning.instances.map((i) => ({ turn: i.turn_index, kind: i.kind, detected: i.detected, rebuttal: i.rebuttal_text ?? i.rebuttal_id, outcome: i.outcome }))
    : derived.map((m) => ({ turn: m.turn_index, kind: m.kind, detected: m.detected, rebuttal: m.rebuttal_line_id, outcome: null as null }));
  const review = learning?.review ?? null;

  return (
    <div className="space-y-4">
      <Card className="space-y-1">
        <h3 className="text-xs font-medium uppercase tracking-wide text-subtle">Review</h3>
        {review ? (
          <p className="mt-1 text-sm text-text">
            Read by <span className="font-medium">{review.model || "a model (name not recorded)"}</span> on {formatTime(Date.parse(review.at) / 1000)} · cost <span className="tabular font-medium">{formatInr(review.cost_inr)}</span>
            {review.status === "error" && <> · <span className="text-danger-fg">failed</span></>}
          </p>
        ) : run ? (
          <p className="mt-1 text-sm text-text">
            Analysed on {formatTime(Date.parse(run.at) / 1000)} · cost <span className="tabular font-medium">{formatInr(run.cost_inr)}</span>
            {run.status === "error" && <> · <span className="text-danger-fg">failed{run.error ? `: ${run.error}` : ""}</span></>}
          </p>
        ) : (
          <p className="mt-1 text-sm text-muted">This call has not been reviewed for learning yet. Use “Re-analyze call” above to have the AI read it.</p>
        )}
      </Card>

      <Card className="space-y-1">
        <h3 className="text-xs font-medium uppercase tracking-wide text-subtle">Suggestions from this call</h3>
        {error ? (
          <p role="alert" className="text-sm text-danger-fg">Could not load the library: {error}</p>
        ) : entries === null ? (
          <div className="space-y-2 py-2" aria-busy="true"><Skeleton className="h-4 w-2/3" /><Skeleton className="h-4 w-1/2" /></div>
        ) : entries.length === 0 ? (
          <p className="py-2 text-sm text-muted">Nothing was suggested from this call.</p>
        ) : (
          <ul className="divide-y divide-border">
            {entries.map((e) => <Suggestion key={e.id} e={e} onApprove={() => patch(e.id, "approved")} onReject={() => patch(e.id, "rejected")} />)}
          </ul>
        )}
      </Card>

      <Card className="space-y-2">
        <h3 className="text-xs font-medium uppercase tracking-wide text-subtle">Objections and questions in this call</h3>
        {learning === undefined ? (
          <Skeleton className="h-4 w-1/2" />
        ) : instances.length === 0 ? (
          <p className="text-sm text-muted">The customer raised no objections or questions.</p>
        ) : (
          <>
            {learning === null && <p className="text-xs text-subtle">Read from the transcript. How each one turned out appears once the server records it.</p>}
            <ul className="divide-y divide-border">
              {instances.map((i) => (
                <li key={i.turn} className="grid gap-x-3 gap-y-1 py-2 text-sm sm:grid-cols-[3rem_9rem_minmax(0,1fr)_6rem] sm:items-baseline">
                  <span className="tabular text-xs text-subtle">turn {i.turn + 1}</span>
                  <span className="flex items-center gap-1.5">
                    <StatusPill tone={i.kind === "objection" ? "warning" : "info"} className="normal-case">{i.kind === "objection" ? typeLabel(i.detected) : humanize(i.detected)}</StatusPill>
                  </span>
                  <span className="min-w-0 break-words text-muted">{i.rebuttal ? <><span className="text-subtle">Answered with </span><span className="text-text">{i.rebuttal}</span></> : <span className="text-subtle">No library answer used</span>}</span>
                  <span>{i.outcome ? <StatusPill tone={OUTCOME[i.outcome][0]} className="normal-case">{OUTCOME[i.outcome][1]}</StatusPill> : <span className="text-xs text-subtle">—</span>}</span>
                </li>
              ))}
            </ul>
          </>
        )}
      </Card>
    </div>
  );
}
