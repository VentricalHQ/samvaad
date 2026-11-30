import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Check, X } from "lucide-react";
import { Button, ErrorState, Skeleton, StatusPill, Textarea } from "@/design-system";
import { cn } from "@/lib/cn";
import { candidateRepliesApi, writerName, type CandidateReply, type CandidateStatus } from "@/lib/candidateReplies";

const STATUSES: [CandidateStatus, string][] = [["pending", "To approve"], ["approved", "Approved"], ["rejected", "Rejected"]];

// One reply the writer wrote: the customer's words, the moment, and what was said. Approving it adds it to the library, so the chooser can use it.
function Row({ c, by, onDone }: { c: CandidateReply; by: string; onDone: (id: string) => void }) {
  const [busy, setBusy] = useState<"approve" | "reject" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [text, setText] = useState<string | null>(null); // null: the writer's reply as it is; a string: being edited
  const edited = text !== null && text.trim() !== c.reply_text.trim();
  const run = async (kind: "approve" | "reject") => {
    setBusy(kind); setError(null);
    try {
      if (kind === "approve") await candidateRepliesApi.approve(c.id, by, edited ? text!.trim() : undefined); else await candidateRepliesApi.reject(c.id, by);
      onDone(c.id);
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); setBusy(null); }
  };
  return (
    <li className="space-y-2 px-4 py-3 text-sm">
      <p className="break-words text-md text-text">“{c.customer_text}”</p>
      <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted">
        {c.label && <StatusPill tone="neutral" className="normal-case">{c.label.replace(/_/g, " ")}</StatusPill>}
        <span>Written by {writerName(c.writer)}</span>
        {c.persona && <span>· {c.persona}</span>}
        {c.call_id && <Link to={`/history/${encodeURIComponent(c.call_id)}${c.turn_index != null ? `?turn=${c.turn_index}` : ""}`} className="text-accent hover:underline">Open the call</Link>}
      </p>
      {text !== null && c.status === "pending"
        ? <Textarea rows={2} value={text} onChange={(e) => setText(e.target.value)} aria-label="The reply to approve" />
        : <p className="rounded-input bg-surface-2 px-3 py-2 text-text">{c.reply_text}</p>}
      {c.original_text && c.original_text !== c.reply_text && <p className="text-xs text-subtle">Edited. The writer wrote: “{c.original_text}”</p>}
      {c.pending_question && <p className="text-xs text-muted">The customer also asked: {c.pending_question}</p>}
      {c.status === "pending" ? (
        <div className="space-y-1.5">
          {error && <p role="alert" className="text-xs text-danger-fg">{error}</p>}
          <div className="flex gap-2">
            <Button size="sm" loading={busy === "approve"} disabled={busy !== null || text?.trim() === ""} onClick={() => void run("approve")}><Check className="h-3.5 w-3.5" />{edited ? "Edit and approve" : "Approve"}</Button>
            {text === null ? <Button size="sm" variant="secondary" disabled={busy !== null} onClick={() => setText(c.reply_text)}>Edit</Button> : <Button size="sm" variant="ghost" disabled={busy !== null} onClick={() => setText(null)}>Undo edit</Button>}
            <Button size="sm" variant="ghost" loading={busy === "reject"} disabled={busy !== null} onClick={() => void run("reject")}><X className="h-3.5 w-3.5" />Reject</Button>
          </div>
        </div>
      ) : (
        <div className="flex flex-wrap items-center gap-3 text-xs text-muted">
          <StatusPill tone={c.status === "approved" ? "success" : "neutral"}>{c.status}</StatusPill>
          {c.decided_by && <span>by {c.decided_by}</span>}
          {c.reason && <span>· {c.reason}</span>}
          {c.audio_url ? <audio controls preload="none" src={c.audio_url} className="h-8" aria-label="The recorded line" /> : null}
        </div>
      )}
    </li>
  );
}

// The writer's replies waiting for a person: approve one and it joins the library; reject it and it is never offered again.
export function NewReplies() {
  const [status, setStatus] = useState<CandidateStatus>("pending");
  const [rows, setRows] = useState<CandidateReply[] | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [by, setBy] = useState("console");
  const load = useCallback(() => { setError(null); setRows(null); candidateRepliesApi.list(status).then(setRows, (e: Error) => setError(e)); }, [status]);
  useEffect(load, [load]);

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div role="group" aria-label="Show" className="flex gap-1">
          {STATUSES.map(([s, label]) => (
            <button key={s} type="button" aria-pressed={status === s} onClick={() => setStatus(s)} className={cn("rounded-pill px-3 py-1 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring", status === s ? "bg-accent-soft font-medium text-accent" : "text-muted hover:text-text")}>{label}</button>
          ))}
        </div>
        {status === "pending" && <label className="inline-flex items-center gap-2 text-sm text-muted">Decided by<input value={by} onChange={(e) => setBy(e.target.value)} className="h-8 w-32 rounded-input border border-border bg-surface px-2 text-sm text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60" /></label>}
      </div>
      {error ? <ErrorState error={error} onRetry={load} />
        : !rows ? <Skeleton className="h-32 w-full" />
        : rows.length === 0 ? <p className="rounded-card border border-border bg-surface p-4 text-sm text-muted">{status === "pending" ? "No new replies are waiting. They appear after calls where the writer wrote a reply." : `No ${status} replies.`}</p>
        : <ul className="divide-y divide-border rounded-card border border-border bg-surface" aria-label="New replies">{rows.map((c) => <Row key={c.id} c={c} by={by.trim() || "console"} onDone={(id) => setRows((r) => (r ?? []).filter((x) => x.id !== id))} />)}</ul>}
    </div>
  );
}
