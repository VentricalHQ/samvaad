import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Check, X } from "lucide-react";
import { Button, ErrorState, Skeleton, StatusPill } from "@/design-system";
import { cn } from "@/lib/cn";
import { getScriptApi } from "@/lib/scriptApi";
import { newQuestionsApi, validTopic, type NewQuestion, type NewQuestionStatus } from "@/lib/newQuestions";

const STATUSES: [NewQuestionStatus, string][] = [["suggested", "To answer"], ["approved", "Approved"], ["rejected", "Rejected"]];
const field = "w-full rounded-input border border-border bg-surface px-3 py-2 text-sm text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60";

// One question: approving it needs a topic and an answer (the draft, if there is one, can stand).
function Row({ q, topics, liveMajor, onDone }: { q: NewQuestion; topics: string[]; liveMajor: number | null; onDone: (id: string) => void }) {
  const open = q.status === "suggested";
  const [topic, setTopic] = useState(q.topic === "questions" ? "" : q.topic);
  const [answer, setAnswer] = useState(q.draft_answer ?? "");
  const [defer, setDefer] = useState(false);
  const [allScripts, setAllScripts] = useState(true); // an approved answer to a new question is usually the same for every script
  const [busy, setBusy] = useState<"approve" | "reject" | null>(null);
  const [error, setError] = useState<string | null>(null);

  const topicOk = validTopic(topic);
  const needAnswer = !answer.trim();
  const run = async (kind: "approve" | "reject") => {
    setBusy(kind); setError(null);
    try {
      if (kind === "approve") await newQuestionsApi.approve(q.id, { topic, answer: answer.trim(), defer, script: allScripts ? null : liveMajor });
      else await newQuestionsApi.reject(q.id);
      onDone(q.id);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setBusy(null);
    }
  };

  return (
    <li className="space-y-3 px-4 py-3 text-sm">
      <div className="space-y-1">
        {q.context.before && <p className="text-xs text-muted">Bot: {q.context.before}</p>}
        <p className="break-words text-md text-text">“{q.question}”</p>
        <p className="text-xs text-muted">
          {q.call_id && <Link to={`/history/${encodeURIComponent(q.call_id)}${q.turn_index != null ? `?turn=${q.turn_index}` : ""}`} className="text-accent hover:underline">Open the call</Link>}
          {q.reason && <>{q.call_id ? " · " : ""}{q.reason}</>}
        </p>
      </div>
      {open ? (
        <div className="space-y-3">
          <div className="grid gap-3 sm:grid-cols-[minmax(0,16rem)_1fr]">
            <label className="space-y-1">
              <span className="text-xs font-medium text-muted">Topic</span>
              <input value={topic} list={`topics-${q.id}`} onChange={(e) => setTopic(e.target.value.trim())} placeholder="Pick one or type a new id, e.g. panel_brand" aria-invalid={topic !== "" && !topicOk} className={cn(field, topic !== "" && !topicOk && "border-danger-fg")} />
              <datalist id={`topics-${q.id}`}>{topics.map((t) => <option key={t} value={t} />)}</datalist>
              {topic !== "" && !topicOk && <span className="block text-xs text-danger-fg">Lower-case letters, digits and _, starting with a letter, 2 to 40 characters.</span>}
            </label>
            <label className="space-y-1">
              <span className="flex flex-wrap items-center gap-2 text-xs font-medium text-muted">Answer, in any language{q.draft_answer && answer === q.draft_answer && q.draft_note && <StatusPill tone="warning" className="normal-case" >Draft, check facts</StatusPill>}</span>
              <textarea value={answer} rows={3} onChange={(e) => setAnswer(e.target.value)} placeholder={q.draft_answer ? undefined : "The facts do not cover this question. Write the answer."} className={field} />
              {q.draft_note && q.draft_answer && <span className="block text-xs text-muted">{q.draft_note}</span>}
            </label>
          </div>
          <div className="flex flex-wrap items-center gap-x-5 gap-y-2 text-sm">
            <label className="inline-flex items-center gap-2"><input type="checkbox" checked={defer} onChange={(e) => setDefer(e.target.checked)} />Only defers to the expert</label>
            <label className="inline-flex items-center gap-2"><input type="checkbox" checked={allScripts} disabled={liveMajor == null} onChange={(e) => setAllScripts(e.target.checked)} />{liveMajor == null ? "All scripts" : <>All scripts <span className="text-muted">(untick for script {liveMajor} only)</span></>}</label>
          </div>
          {error && <p role="alert" className="text-xs text-danger-fg">{error}</p>}
          <div className="flex gap-2">
            <Button size="sm" loading={busy === "approve"} disabled={busy !== null || !topicOk || needAnswer} onClick={() => void run("approve")}><Check className="h-3.5 w-3.5" />Approve</Button>
            <Button size="sm" variant="ghost" loading={busy === "reject"} disabled={busy !== null} onClick={() => void run("reject")}><X className="h-3.5 w-3.5" />Reject</Button>
          </div>
        </div>
      ) : (
        <p className="text-xs text-muted"><StatusPill tone={q.status === "approved" ? "success" : "neutral"}>{q.status}</StatusPill>{q.status === "approved" && q.topic !== "questions" && <> as <span className="font-medium text-text">{q.topic}</span></>}</p>
      )}
    </li>
  );
}

// Questions customers asked that the bot had no answer for. An approved answer joins the topic's replies and the customer's
// words teach the bot to recognise it. `topics` are the existing Q&A topics. Answers default to the live script's major version.
export function NewQuestions({ topics }: { topics: string[] }) {
  const [liveMajor, setLiveMajor] = useState<number | null | undefined>(undefined); // undefined: not known yet
  useEffect(() => { getScriptApi().versions().then((l) => setLiveMajor(Number.parseInt(l.live, 10) || null), () => setLiveMajor(null)); }, []);
  const [status, setStatus] = useState<NewQuestionStatus>("suggested");
  const [rows, setRows] = useState<NewQuestion[] | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const load = useCallback(() => { setError(null); setRows(null); newQuestionsApi.list(status).then(setRows, (e: Error) => setError(e)); }, [status]);
  useEffect(load, [load]);

  return (
    <div className="space-y-3">
      <div role="group" aria-label="Show" className="flex gap-1">
        {STATUSES.map(([s, label]) => (
          <button key={s} type="button" aria-pressed={status === s} onClick={() => setStatus(s)} className={cn("rounded-pill px-3 py-1 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring", status === s ? "bg-accent-soft font-medium text-accent" : "text-muted hover:text-text")}>{label}</button>
        ))}
      </div>
      {error ? <ErrorState error={error} onRetry={load} />
        : !rows || liveMajor === undefined ? <Skeleton className="h-32 w-full" />
        : rows.length === 0 ? <p className="rounded-card border border-border bg-surface p-4 text-sm text-muted">{status === "suggested" ? "No new questions are waiting. They appear after a call, when the bot noted a question for the expert." : `No ${status} questions.`}</p>
        : <ul className="divide-y divide-border rounded-card border border-border bg-surface" aria-label="New questions">{rows.map((q) => <Row key={q.id} q={q} topics={topics} liveMajor={liveMajor} onDone={(id) => setRows((r) => (r ?? []).filter((x) => x.id !== id))} />)}</ul>}
    </div>
  );
}
