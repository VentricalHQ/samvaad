import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { ExternalLink } from "lucide-react";
import { Button, StatusPill } from "@/design-system";
import type { ObjectionsApi, ObjEntry, TypeGroups } from "@/lib/objections";
import { botThought, FINDING_LABEL, findingOf, REJECT_TEXT, reviewerSuggests } from "../objections/lesson";
import { CONVERT_HINT, WrittenAs } from "../objections/Converted";
import { sourceOf, typeLabel } from "../objections/model";
import { ContextSnippet } from "./ContextSnippet";
import { defaultMeaning, describePlan, meaningGroups, planSave, RIGHT, takesAnswer } from "./meaning";
import { KIND_SAYS } from "./rows";
import { saveLesson } from "./save";

const select = "h-9 w-full rounded-input border border-border bg-surface px-3 text-sm text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60 sm:max-w-sm";

// One lesson as a short "teach the bot" form: what happened, what the reviewer thinks, then what the customer
// really meant and (optionally) what the bot should have said. Nothing is saved until Save lesson.
export function TeachCard({
  api, entry, groups, onSkip, onSaved, onAnswerSaved, onEntryChanged, onMerged,
}: {
  api: ObjectionsApi;
  entry: ObjEntry;
  groups: TypeGroups;
  onSkip: () => void;
  onSaved: (decided: ObjEntry) => void; // approved or rejected: it leaves the list
  onAnswerSaved: (e: ObjEntry) => void;
  onEntryChanged: (e: ObjEntry) => void;
  onMerged: (label: string) => void; // the new meaning already existed in the library
}) {
  const [meaning, setMeaning] = useState(defaultMeaning(entry));
  const [answer, setAnswer] = useState("");
  const [busy, setBusy] = useState<"save" | "reject" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [answerSaved, setAnswerSaved] = useState<ObjEntry | null>(null);
  const fromCall = (sourceOf(entry) === "real_call" || sourceOf(entry) === "human_call") && entry.call_id != null;
  const finding = findingOf(entry);
  const thought = botThought(entry);
  const suggests = reviewerSuggests(entry);
  const optionGroups = useMemo(() => meaningGroups(entry, groups), [entry, groups]);
  const canAnswer = takesAnswer(meaning);
  const text = answer.trim();

  const go = async (kind: "save" | "reject") => {
    setBusy(kind);
    setError(null);
    try {
      const plan = kind === "reject" ? planSave(entry, RIGHT, "") : planSave(entry, meaning, canAnswer ? text : "");
      let decided: ObjEntry | null = null;
      await saveLesson(api, entry, plan, {
        answerAlreadySaved: answerSaved !== null,
        onAnswer: (e) => { setAnswerSaved(e); onAnswerSaved(e); },
        onEntry: onEntryChanged,
        merged: () => { if (plan.action !== "approve") return; const t = typeLabel(plan.type ?? entry.type); onMerged(plan.kind === "negative" ? `a look-alike, not “${t}”` : t); },
        decided: (e) => { decided = e; },
      });
      if (decided) onSaved(decided);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setBusy(null);
    }
  };

  return (
    <div className="space-y-4">
      <div className="grid gap-x-8 gap-y-4 xl:grid-cols-2">
      <div className="min-w-0 space-y-3">
        <p className="text-sm text-muted"><span className="font-medium text-text">Lesson</span> — {KIND_SAYS.lesson.says}. Nothing changes until you save it.</p>
        {finding && <StatusPill tone="warning" className="normal-case">{FINDING_LABEL[finding]}</StatusPill>}

            {/* The remark being taught, stated on its own: the call context below may show a longer exchange. */}
            <p className="break-words text-md text-text"><span className="text-sm font-medium text-muted">Remark: </span><span className="rounded-sm bg-accent-soft px-1">“{entry.text}”</span></p>
            {entry.call_id && <ContextSnippet api={api} entry={entry} />}

            <div className="space-y-1 text-sm">
              {thought && <p><span className="font-medium text-text">The bot understood it as:</span> <span className="text-muted">{thought}</span></p>}
              <p><span className="font-medium text-text">AI reviewer thinks:</span> <span className="text-muted">{suggests}</span>{entry.reason && <span className="text-muted"> — {entry.reason}</span>}</p>
            </div>

      </div>
      <div className="min-w-0 space-y-3">
            <div className="space-y-1.5">
              <label htmlFor={`meaning-${entry.id}`} className="block text-sm font-medium text-text">What did the customer really mean?</label>
              <select id={`meaning-${entry.id}`} value={meaning} onChange={(e) => setMeaning(e.target.value)} disabled={busy !== null} className={select}>
                {optionGroups.map((g) => (
                  <optgroup key={g.label} label={g.label}>
                    {g.options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                  </optgroup>
                ))}
              </select>
              <p className="text-xs text-muted" aria-live="polite">{describePlan(entry, meaning, text)}</p>
            </div>

            <div className="space-y-1.5">
              <label htmlFor={`answer-${entry.id}`} className="block text-sm font-medium text-text">
                What should the bot have said? <span className="font-normal text-subtle">(optional)</span>
              </label>
              <textarea
                id={`answer-${entry.id}`}
                value={answer}
                rows={2}
                disabled={!canAnswer || busy !== null}
                onChange={(e) => { setAnswer(e.target.value); if (error) setError(null); }}
                placeholder={canAnswer ? "Write the reply you would want the bot to give. No prices, savings or discounts." : meaning === RIGHT ? "Not needed: the bot was right." : "Not needed for a look-alike."}
                className="w-full rounded-input border border-border bg-surface px-3 py-2 text-sm text-text placeholder:text-subtle focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60 disabled:opacity-60"
              />
              {canAnswer && !answerSaved && <p className="text-xs text-muted">{CONVERT_HINT}</p>}
              {canAnswer && text && <p className="text-xs text-muted">Saved as a proposed answer for “{typeLabel(meaning.slice("type:".length))}”. It waits in Review for a final approval, so the bot will not say it yet.</p>}
              {answerSaved && (
                <div className="text-xs">
                  <p className="text-success-fg">Your answer is saved as a proposal: “{answerSaved.text}”. If saving the lesson failed, try again: it will not be added twice.</p>
                  <WrittenAs entry={answerSaved} />
                </div>
              )}
            </div>

            {error && <p role="alert" className="text-sm text-danger-fg">{error}</p>}
      </div>
      </div>

      <div className="flex flex-wrap items-center gap-2 border-t border-border pt-3">
          <Button size="sm" loading={busy === "save"} disabled={busy !== null} onClick={() => void go("save")}>Save lesson</Button>
          <Button size="sm" variant="secondary" disabled={busy !== null} onClick={onSkip} title="Leave it for later">Skip</Button>
          <button
            type="button"
            disabled={busy !== null}
            onClick={() => void go("reject")}
            title={REJECT_TEXT}
            className="rounded-input px-2 py-1 text-xs text-muted underline-offset-2 hover:text-danger-fg hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
          >
            {busy === "reject" ? "Rejecting…" : "Not useful"}
          </button>
          {fromCall && (
            <Link
              to={`/history/${encodeURIComponent(entry.call_id!)}${entry.turn_index != null ? `?turn=${entry.turn_index}` : ""}`}
              className="ml-auto inline-flex h-8 items-center gap-1.5 rounded-input px-2 text-sm font-medium text-accent hover:bg-accent-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              Open call<ExternalLink className="h-3.5 w-3.5" aria-hidden />
            </Link>
          )}
      </div>
    </div>
  );
}

