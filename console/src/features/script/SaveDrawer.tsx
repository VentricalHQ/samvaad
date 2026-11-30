import { useEffect, useState } from "react";
import { Button, Drawer, Input, Textarea } from "@/design-system";
import type { BumpPreview, Change, ScriptApi } from "@/lib/script";
import { PlaceholderText } from "./Bits";
import { moodLabel } from "./model";

const AUTHOR_KEY = "voice.script.author";
const savedAuthor = () => { try { return localStorage.getItem(AUTHOR_KEY) ?? ""; } catch { return ""; } };

// Saving makes a NEW version (never live). A locked line needs the "spoken exactly as written" agreement first.
export function SaveDrawer({ api, base, open, changes, locked, busy, onClose, onSave }: { api: ScriptApi; base: string; open: boolean; changes: Change[]; locked: boolean; busy: boolean; onClose: () => void; onSave: (note: string, author: string, confirmLocked: boolean) => void }) {
  const [note, setNote] = useState("");
  const [author, setAuthor] = useState(savedAuthor);
  const [agreed, setAgreed] = useState(false);
  // What the server would create (it decides the bump; nothing is saved). Asked with confirm_locked so a locked line still previews.
  const [bump, setBump] = useState<BumpPreview | null>(null);
  const [bumpErr, setBumpErr] = useState<string | null>(null);
  useEffect(() => {
    if (!open) return;
    setBump(null); setBumpErr(null);
    api.bump({ base_version: base, changes, note: "", author: "console", confirm_locked: true }).then(setBump, (e: Error) => setBumpErr(e.message));
  }, [api, base, changes, open]);

  const save = () => {
    const a = author.trim() || "console";
    try { localStorage.setItem(AUTHOR_KEY, a); } catch { /* private window */ }
    onSave(note.trim(), a, locked && agreed);
  };
  return (
    <Drawer
      open={open}
      onClose={onClose}
      title="Save as a new version"
      description={`${changes.length} change${changes.length === 1 ? "" : "s"}. Calls do not change until you make it live.`}
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button onClick={save} loading={busy} disabled={locked && !agreed}>Save</Button></>}
    >
      <div className="space-y-4">
        {bump && <p className="rounded-input bg-accent-soft px-3 py-2 text-sm text-accent">This will create <strong className="tabular">{bump.next_version}</strong> ({bump.bump}: {bump.reason}).</p>}
        {bumpErr && <p role="alert" className="rounded-input bg-warning-bg px-3 py-2 text-sm text-warning-fg">Could not work out the new version: {bumpErr}</p>}
        <label className="block text-sm"><span className="mb-1 block font-medium">Note <span className="font-normal text-subtle">(optional)</span></span>
          <Textarea value={note} onChange={(e) => setNote(e.target.value)} placeholder="Why this change, in a few words" rows={2} /></label>
        <label className="block text-sm"><span className="mb-1 block font-medium">Saved by</span><Input value={author} onChange={(e) => setAuthor(e.target.value)} placeholder="console" /></label>
        {locked && (
          <label className="flex items-start gap-2 rounded-input border border-warning-fg/30 bg-warning-bg p-3 text-sm text-warning-fg">
            <input type="checkbox" checked={agreed} onChange={(e) => setAgreed(e.target.checked)} className="mt-0.5" />
            <span>One or more locked lines are changed. A locked line is spoken exactly as written, without any rewording. I have checked the wording.</span>
          </label>
        )}
        <ul className="space-y-1.5 text-sm">
          {changes.map((c, i) => (
            <li key={i} className="rounded-input bg-surface-2 px-3 py-2">
              <code className="font-mono text-xs text-subtle">{c.line_id}</code>
              <span className="ml-2 text-xs text-muted">{moodLabel(c.mood)} · {c.op === "add" ? "new variant" : c.op === "remove" ? `remove variant ${(c.index ?? 0) + 1}` : `variant ${(c.index ?? 0) + 1}`}</span>
              {c.text !== undefined && <div className="mt-0.5"><PlaceholderText text={c.text} /></div>}
            </li>
          ))}
        </ul>
      </div>
    </Drawer>
  );
}
