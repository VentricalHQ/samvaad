import { useEffect, useMemo, useState } from "react";
import { Card, Skeleton, StatusPill } from "@/design-system";
import { getObjectionsApi } from "@/lib/objectionsApi";
import type { HcRecord } from "@/lib/humanCalls";
import type { ObjEntry } from "@/lib/objections";
import { humanize } from "@/lib/format";
import { Suggestion } from "../history/LearningTab";
import { typeLabel } from "../objections/model";

const OUTCOME = { recovered: ["success", "Customer carried on"], lost: ["danger", "Customer was lost"] } as const;

// What this human call taught the library: the lessons it produced (approve or reject them here), the moments in the
// call that raised them, and any lesson the claims check left out, with the reason.
export function HumanLearningTab({ rec }: { rec: HcRecord }) {
  const api = useMemo(() => getObjectionsApi(), []);
  const [entries, setEntries] = useState<ObjEntry[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    setEntries(null);
    // Ask for this call's entries, and keep only those in case the server ignores the filter.
    api.list({ call_id: rec.id }).then((lib) => setEntries(lib.items.filter((i) => i.call_id === rec.id)), (e: Error) => setError(e.message));
  }, [api, rec.id, rec.status]);

  const patch = async (id: string, status: "approved" | "rejected") => {
    const e = await api.update(id, { status });
    setEntries((list) => (list ? (status === "rejected" ? list.filter((x) => x.id !== id) : list.map((x) => (x.id === id ? e : x))) : list));
  };
  const a = rec.analysis;

  return (
    <div className="space-y-4">
      <Card className="space-y-1">
        <h3 className="text-xs font-medium uppercase tracking-wide text-subtle">Lessons from this call</h3>
        {error ? <p role="alert" className="text-sm text-danger-fg">Could not load the library: {error}</p>
          : entries === null ? <div className="space-y-2 py-2" aria-busy="true"><Skeleton className="h-4 w-2/3" /><Skeleton className="h-4 w-1/2" /></div>
          : entries.length === 0 ? <p className="py-2 text-sm text-muted">{rec.status === "done" ? "Nothing was suggested from this call." : "Lessons appear here once the call has been read."}</p>
          : <ul className="divide-y divide-border">{entries.map((e) => <Suggestion key={e.id} e={e} onApprove={() => patch(e.id, "approved")} onReject={() => patch(e.id, "rejected")} />)}</ul>}
      </Card>

      {a && (
        <Card className="space-y-2">
          <h3 className="text-xs font-medium uppercase tracking-wide text-subtle">Objections and questions in this call</h3>
          {a.objections.length + a.questions.length === 0 ? <p className="text-sm text-muted">The customer raised no objections or questions.</p> : (
            <ul className="divide-y divide-border">
              {a.objections.map((o) => (
                <li key={`o${o.turn_index}`} className="space-y-1 py-2 text-sm">
                  <div className="flex flex-wrap items-center gap-2">
                    <StatusPill tone="warning" className="normal-case">{typeLabel(o.type)}</StatusPill>
                    <span className="tabular text-xs text-subtle">turn {o.turn_index + 1}</span>
                    <StatusPill tone={OUTCOME[o.outcome_after][0]} className="normal-case">{OUTCOME[o.outcome_after][1]}</StatusPill>
                  </div>
                  <p className="break-words text-text">“{o.customer_text}”</p>
                  <p className="break-words text-muted"><span className="text-subtle">The caller said </span>{o.agent_response_text}</p>
                </li>
              ))}
              {a.questions.map((q) => (
                <li key={`q${q.turn_index}`} className="space-y-1 py-2 text-sm">
                  <div className="flex flex-wrap items-center gap-2">
                    <StatusPill tone="info" className="normal-case">{humanize(q.topic)}</StatusPill>
                    <span className="tabular text-xs text-subtle">turn {q.turn_index + 1}</span>
                  </div>
                  <p className="break-words text-text">“{q.text}”</p>
                  <p className="break-words text-muted"><span className="text-subtle">The caller answered </span>{q.agent_answer_text}</p>
                </li>
              ))}
            </ul>
          )}
        </Card>
      )}

      {rec.dropped && rec.dropped.length > 0 && (
        <Card className="space-y-2">
          <h3 className="text-xs font-medium uppercase tracking-wide text-subtle">Left out</h3>
          <p className="text-xs text-muted">Lessons the AI proposed that were not kept, and why.</p>
          <ul className="divide-y divide-border">
            {rec.dropped.map((d, i) => (
              <li key={i} className="space-y-0.5 py-2 text-sm">
                <p className="break-words text-text">“{d.text}”</p>
                <p className="text-xs text-muted">{typeLabel(d.type)} · {d.why}</p>
              </li>
            ))}
          </ul>
        </Card>
      )}
    </div>
  );
}
