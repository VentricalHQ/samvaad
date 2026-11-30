import { useEffect, useState } from "react";
import { Button, Drawer, Input, Textarea } from "@/design-system";
import { GROUPS, labelName } from "@/features/gold/model";
import { lineName } from "@/lib/lineNames";
import { type CorrectionsApi, type NewCorrection } from "@/lib/samvadCorrections";

export type CorrectionTarget =
  | { kind: "move"; turnIndex: number; botLine: string | null; samvadLine: string | null; candidates: string[] }
  | { kind: "intent"; turnIndex: number; samvadLabel: string | null; text: string };

const BY_KEY = "voice.script.author";
const savedBy = () => { try { return localStorage.getItem(BY_KEY) ?? ""; } catch { return ""; } };

// "Samvaad was wrong": pick what it should have done. A move is picked from the lines the chooser could choose between; an intent from the labels.
// It is saved as pending in Review; only an approved one trains Samvaad.
export function CorrectionDrawer({ api, callId, target, onClose, onSaved }: { api: CorrectionsApi; callId: string; target: CorrectionTarget | null; onClose: () => void; onSaved: () => void }) {
  const [right, setRight] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const [by, setBy] = useState(savedBy);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { setRight(null); setNote(""); setErr(null); }, [target]);
  if (!target) return <Drawer open={false} title="" onClose={onClose}>{null}</Drawer>;

  const options = target.kind === "move" ? target.candidates.filter((c) => c !== target.samvadLine) : GROUPS.flatMap((g) => g.labels).filter((l) => l !== target.samvadLabel);
  const name = target.kind === "move" ? lineName : labelName;
  const save = async () => {
    if (!right) return;
    const who = by.trim() || "console";
    const body: NewCorrection = target.kind === "move"
      ? { turn_index: target.turnIndex, kind: "move", bot_line: target.botLine, samvad_line: target.samvadLine, right_line: right, note: note.trim() || undefined, by: who }
      : { turn_index: target.turnIndex, kind: "intent", samvad_label: target.samvadLabel, right_label: right, note: note.trim() || undefined, by: who };
    setBusy(true); setErr(null);
    try { await api.submit(callId, body); try { localStorage.setItem(BY_KEY, who); } catch { /* private window */ } onSaved(); } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  return (
    <Drawer open onClose={onClose} title={target.kind === "move" ? "Samvaad was wrong: the right move" : "Samvaad misread this line"}
      description={target.kind === "move" ? `The bot said ${lineName(target.botLine)}; Samvaad would have said ${lineName(target.samvadLine)}.` : `Samvaad read “${target.text.length > 60 ? `${target.text.slice(0, 60)}…` : target.text}” as ${labelName(target.samvadLabel ?? "?")}.`}
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button onClick={save} loading={busy} disabled={!right}>Save for review</Button></>}>
      <div className="space-y-4">
        {err && <p role="alert" className="rounded-input bg-danger-bg px-3 py-2 text-sm text-danger-fg">{err}</p>}
        <div role="radiogroup" aria-label={target.kind === "move" ? "The right move" : "The right label"} className="space-y-1.5">
          <p className="text-sm font-medium">{target.kind === "move" ? "What should the bot have said?" : "What was it really?"}</p>
          {options.map((o) => (
            <label key={o} className="flex cursor-pointer items-center gap-2 rounded-input border border-border px-3 py-2 text-sm hover:bg-surface-2">
              <input type="radio" name="right" checked={right === o} onChange={() => setRight(o)} className="accent-[var(--accent)]" />{name(o)}{target.kind === "move" && o === target.botLine && <span className="text-xs text-subtle">(what the bot said)</span>}
            </label>
          ))}
        </div>
        <label className="block text-sm"><span className="mb-1 block font-medium">Note <span className="font-normal text-subtle">(optional)</span></span><Textarea value={note} onChange={(e) => setNote(e.target.value)} rows={3} /></label>
        <label className="block text-sm"><span className="mb-1 block font-medium">Your name</span><Input value={by} onChange={(e) => setBy(e.target.value)} placeholder="console" /></label>
        <p className="text-xs text-muted">This goes to Review as pending. It only trains Samvaad once someone approves it.</p>
      </div>
    </Drawer>
  );
}
