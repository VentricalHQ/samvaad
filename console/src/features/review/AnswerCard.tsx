import { useState } from "react";
import { Check, Pencil, X } from "lucide-react";
import { Button } from "@/design-system";
import type { ObjectionsApi, ObjEntry } from "@/lib/objections";
import { WrittenAs, CONVERT_HINT } from "../objections/Converted";
import { effectText, REJECT_TEXT } from "../objections/lesson";
import { typeLabel } from "../objections/model";
import { flagsOf, KIND_SAYS } from "./rows";
import { saveLesson } from "./save";

// A proposed ANSWER (wording the bot may say): from a review, a human call or Generate. Unlike a lesson, approving it lets
// the bot say it, so its converted text, what was typed and the warnings sit right here, with Approve / Edit / Reject.
export function AnswerCard({ api, entry, onSaved, onChanged }: { api: ObjectionsApi; entry: ObjEntry; onSaved: (decided: ObjEntry) => void; onChanged: (e: ObjEntry) => void }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(entry.text);
  const [busy, setBusy] = useState<"approve" | "reject" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const { plain } = flagsOf(entry.reason);

  const run = async (kind: "approve" | "reject") => {
    setBusy(kind);
    setError(null);
    try {
      if (kind === "approve" && editing && draft.trim() && draft.trim() !== entry.text) onChanged(await api.update(entry.id, { text: draft.trim() }));
      await saveLesson(api, entry, kind === "reject" ? { action: "reject" } : { action: "approve" }, { decided: onSaved });
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setBusy(null);
    }
  };

  return (
    <div className="space-y-3">
      <p className="text-sm text-muted"><span className="font-medium text-text">Proposed answer</span> — {KIND_SAYS.answer.says}, on calls, once you approve it.</p>
      {editing ? (
        <div className="space-y-1">
          <textarea autoFocus value={draft} rows={3} aria-label="Edit the answer" onChange={(e) => setDraft(e.target.value)} className="w-full rounded-input border border-border bg-surface px-3 py-2 text-sm text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60" />
          <p className="text-xs text-muted">{CONVERT_HINT}</p>
        </div>
      ) : (
        <div>
          <p className="break-words text-md text-text">For <strong className="font-semibold">{typeLabel(entry.type)}</strong>: <span className="rounded-sm bg-accent-soft px-1">“{entry.text}”</span></p>
          <WrittenAs entry={{ ...entry, reason: null }} />
        </div>
      )}
      {plain && <p className="text-sm text-muted"><span className="font-medium text-text">Why: </span>{plain}</p>}
      <p className="text-xs text-muted">{effectText(entry)}</p>
      {error && <p role="alert" className="text-xs text-danger-fg">{error}</p>}
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" loading={busy === "approve"} disabled={busy !== null} onClick={() => void run("approve")}><Check className="h-3.5 w-3.5" />Approve</Button>
        {!editing && <Button size="sm" variant="secondary" disabled={busy !== null} onClick={() => setEditing(true)}><Pencil className="h-3.5 w-3.5" />Edit</Button>}
        {editing && <Button size="sm" variant="secondary" disabled={busy !== null} onClick={() => { setEditing(false); setDraft(entry.text); }}>Cancel edit</Button>}
        <Button size="sm" variant="ghost" loading={busy === "reject"} disabled={busy !== null} onClick={() => void run("reject")} title={REJECT_TEXT}><X className="h-3.5 w-3.5" />Reject</Button>
      </div>
    </div>
  );
}
