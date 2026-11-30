import { useState } from "react";
import { Lock, Pencil, Plus, RotateCcw, Trash2 } from "lucide-react";
import { Button, Textarea } from "@/design-system";
import { cn } from "@/lib/cn";
import type { Change, EditProblem, ScriptApi, ScriptGroup, ScriptLine } from "@/lib/script";
import { PlaceholderText, PlayButton, Reasons } from "./Bits";
import { type Edits, MAX_PER_MOOD, MAX_WORDS, localProblems, moodLabel, problemFor, setEdit, sortMoods, stageName, textsOf, wordCount } from "./model";

const STANDARD = ["normal", "empathetic", "brisk", "continue"];
const SEED_STAGES = new Set(["objections", "faq"]); // the script file only seeds these: the replies calls use live in the Replies library
const iconBtn = "inline-flex h-7 w-7 items-center justify-center rounded-input text-subtle hover:bg-surface-2 hover:text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";

type RowProps = {
  api: ScriptApi; line: ScriptLine; edits: Edits; onEdits: (e: Edits) => void; editable: boolean;
  problems: EditProblem[]; changes: Change[]; unlocked: boolean; onUnlock: () => void;
};

// One script line: its id and notes in the left column, and a row per variant (mood, text, actions). The text is edited in place.
function LineRows({ api, line, edits, onEdits, editable, problems, changes, unlocked, onUnlock }: RowProps) {
  const [editing, setEditing] = useState<string | null>(null); // "mood:index"
  const [asking, setAsking] = useState<string | null>(null); // locked confirm pending for this key
  const [adding, setAdding] = useState<{ mood: string; text: string } | null>(null);
  const moods = sortMoods([...new Set([...Object.keys(line.variants), ...Object.keys(edits[line.id] ?? {})])]);
  const dirty = !!edits[line.id];
  const set = (mood: string, texts: string[]) => onEdits(setEdit(edits, line, mood, texts));
  const start = (key: string) => { if (line.locked && !unlocked) setAsking(key); else setEditing(key); };
  const free = STANDARD.find((m) => textsOf(line, edits, m).length < MAX_PER_MOOD);
  const lineProblems = problems.filter((p) => p.line_id === line.id && !moods.includes(p.mood));

  return (
    <div id={`line-${line.id}`} className={cn("grid gap-x-4 border-b border-border py-2.5 md:grid-cols-[11rem_minmax(0,1fr)]", dirty && "bg-accent-soft/40")}>
      <div className="min-w-0 pb-1 md:pb-0">
        <code className="break-all font-mono text-xs text-muted">{line.id}</code>
        <div className="mt-1 flex flex-wrap items-center gap-1">
          {line.locked && <span className="inline-flex items-center gap-1 rounded-pill bg-neutral-bg px-1.5 py-px text-[11px] font-medium text-neutral-fg" title="Spoken exactly as written"><Lock className="h-3 w-3" aria-hidden />Locked</span>}
          {dirty && <span className="rounded-pill bg-accent-soft px-1.5 py-px text-[11px] font-medium text-accent">Edited</span>}
          {changes.length > 0 && !dirty && <span className="rounded-pill bg-info-bg px-1.5 py-px text-[11px] font-medium text-info-fg">Changed here</span>}
        </div>
        {line.describe && <p className="mt-1 text-xs text-subtle">{line.describe}</p>}
        {line.placeholders.length > 0 && <p className="mt-0.5 text-xs text-subtle">fills {line.placeholders.map((p) => `{${p}}`).join(" ")}</p>}
      </div>

      <div className="min-w-0">
        <div className="divide-y divide-border/60">
          {moods.map((mood) => textsOf(line, edits, mood).map((text, i, texts) => {
            const key = `${mood}:${i}`;
            const saved = line.variants[mood] ?? [];
            const isEditing = editing === key;
            const edited = saved[i] !== text;
            const server = problemFor(problems, line.id, mood, i);
            const local = isEditing || edited ? localProblems(line, text) : [];
            const typed = changes.find((c) => c.original_text && c.mood === mood && c.text === text)?.original_text;
            const canRemove = editable && texts.length > 1; // a mood keeps at least one variant
            return (
              <div key={key} className="grid grid-cols-[4.75rem_minmax(0,1fr)_auto] items-start gap-x-2 py-1 first:pt-0 last:pb-0">
                <span className="pt-1 text-xs text-muted">{moodLabel(mood)}{texts.length > 1 && <span className="text-subtle"> {i + 1}</span>}</span>
                <div className="min-w-0">
                  {isEditing ? (
                    <div>
                      <Textarea autoFocus rows={2} value={text} onChange={(e) => set(mood, texts.map((t, j) => (j === i ? e.target.value : t)))} aria-label={`${line.id} ${moodLabel(mood)} ${i + 1}`} invalid={local.length > 0 || server.length > 0} />
                      <p className="mt-1 text-xs text-subtle"><span className={cn("tabular", wordCount(text) > MAX_WORDS && "text-danger-fg")}>{wordCount(text)}/{MAX_WORDS} words</span> · Write in any language; it will be converted to how Pari speaks.</p>
                      <div className="mt-1.5 flex gap-2">
                        <Button size="sm" onClick={() => setEditing(null)}>Done</Button>
                        {edited && <Button size="sm" variant="ghost" onClick={() => { set(mood, i < saved.length ? texts.map((t, j) => (j === i ? saved[i] : t)) : texts.filter((_, j) => j !== i)); setEditing(null); }}><RotateCcw className="h-3.5 w-3.5" aria-hidden />Revert</Button>}
                      </div>
                    </div>
                  ) : (
                    <button type="button" disabled={!editable} onClick={() => start(key)} title={editable ? "Click to edit" : undefined}
                      className={cn("w-full rounded-input py-1 text-left text-sm", editable && "-mx-1 px-1 hover:bg-surface-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring", edited && "text-accent")}>
                      <PlaceholderText text={text} />
                    </button>
                  )}
                  {typed && !isEditing && <p className="text-xs text-subtle">You wrote: “{typed}”</p>}
                  <Reasons reasons={[...local, ...server]} />
                  {asking === key && (
                    <div role="alertdialog" aria-label="Locked line" className="mt-1.5 rounded-input border border-warning-fg/30 bg-warning-bg p-2.5 text-sm text-warning-fg">
                      <p>This line is spoken exactly as written, without any rewording. Edit it anyway?</p>
                      <div className="mt-2 flex gap-2"><Button size="sm" onClick={() => { onUnlock(); setAsking(null); setEditing(key); }}>Edit anyway</Button><Button size="sm" variant="ghost" onClick={() => setAsking(null)}>Cancel</Button></div>
                    </div>
                  )}
                </div>
                <div className="flex shrink-0 items-center">
                  {edited && !isEditing && <span className="mr-1 text-[11px] font-medium text-accent">edited</span>}
                  <PlayButton api={api} text={text} tone={line.tone} />
                  {editable && !isEditing && <button type="button" aria-label="Edit" title="Edit" onClick={() => start(key)} className={iconBtn}><Pencil className="h-3.5 w-3.5" aria-hidden /></button>}
                  {canRemove && <button type="button" aria-label="Remove this variant" title="Remove this variant" onClick={() => { if (line.locked && !unlocked) { setAsking(key); return; } set(mood, texts.filter((_, j) => j !== i)); setEditing(null); }} className={cn(iconBtn, "hover:bg-danger-bg hover:text-danger-fg")}><Trash2 className="h-3.5 w-3.5" aria-hidden /></button>}
                </div>
              </div>
            );
          }))}
        </div>
        <Reasons reasons={lineProblems.flatMap((p) => p.reasons)} />

        {editable && (adding ? (
          <div className="mt-2 rounded-input border border-border bg-surface-2 p-2.5">
            <div className="flex flex-wrap items-center gap-2">
              <label className="text-xs font-medium text-muted" htmlFor={`add-${line.id}`}>Add a variant for</label>
              <select id={`add-${line.id}`} value={adding.mood} onChange={(e) => setAdding({ ...adding, mood: e.target.value })} className="h-8 rounded-input border border-border bg-surface px-2 text-sm">
                {STANDARD.filter((m) => textsOf(line, edits, m).length < MAX_PER_MOOD).map((m) => <option key={m} value={m}>{moodLabel(m)}</option>)}
              </select>
            </div>
            <Textarea className="mt-2" autoFocus rows={2} value={adding.text} onChange={(e) => setAdding({ ...adding, text: e.target.value })} aria-label="New variant" placeholder="Write in any language; it will be converted to how Pari speaks." />
            <Reasons reasons={localProblems(line, adding.text).filter(() => adding.text.trim() !== "")} />
            <div className="mt-2 flex gap-2">
              <Button size="sm" disabled={!adding.text.trim()} onClick={() => { set(adding.mood, [...textsOf(line, edits, adding.mood), adding.text.trim()]); setAdding(null); }}>Add</Button>
              <Button size="sm" variant="ghost" onClick={() => setAdding(null)}>Cancel</Button>
            </div>
          </div>
        ) : free && (
          <Button size="sm" variant="ghost" className="mt-1" onClick={() => { if (line.locked && !unlocked) { setAsking("add"); return; } setAdding({ mood: free, text: "" }); }}><Plus className="h-3.5 w-3.5" aria-hidden />Add variant</Button>
        ))}
        {asking === "add" && (
          <div role="alertdialog" aria-label="Locked line" className="mt-1.5 rounded-input border border-warning-fg/30 bg-warning-bg p-2.5 text-sm text-warning-fg">
            <p>This line is spoken exactly as written, without any rewording. Change it anyway?</p>
            <div className="mt-2 flex gap-2"><Button size="sm" onClick={() => { onUnlock(); setAsking(null); setAdding({ mood: free ?? "normal", text: "" }); }}>Change anyway</Button><Button size="sm" variant="ghost" onClick={() => setAsking(null)}>Cancel</Button></div>
          </div>
        )}
      </div>
    </div>
  );
}

// The version's lines by stage in call order, as a table: line | variant, text, actions. A sticky stage navigator sits on the left
// (above the table on a phone). Edits are kept by the page; this only shows and changes them.
export function LinesTable({ api, groups, edits, onEdits, editable, problems, changes, unlocked, onUnlock }: Omit<RowProps, "line" | "changes" | "unlocked" | "onUnlock"> & { groups: ScriptGroup[]; changes: Change[]; unlocked: Set<string>; onUnlock: (id: string) => void }) {
  const jump = (stage: string) => document.getElementById(`stage-${stage}`)?.scrollIntoView({ behavior: "smooth", block: "start" });
  return (
    <div className="lg:grid lg:grid-cols-[10.5rem_minmax(0,1fr)] lg:gap-6">
      <nav aria-label="Stages" className="-mx-1 mb-3 flex gap-1.5 overflow-x-auto px-1 pb-1 lg:sticky lg:top-0 lg:mx-0 lg:mb-0 lg:max-h-[calc(100dvh-13rem)] lg:flex-col lg:gap-0.5 lg:self-start lg:overflow-y-auto lg:px-0 lg:pb-0">
        {groups.map((g) => (
          <button key={g.stage} type="button" onClick={() => jump(g.stage)} className="flex shrink-0 items-center justify-between gap-3 rounded-input border border-border bg-surface px-2.5 py-1 text-left text-xs font-medium text-muted hover:bg-surface-2 hover:text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring lg:border-transparent lg:bg-transparent">
            <span className="truncate">{stageName(g.stage)}</span><span className="tabular text-subtle">{g.lines.length}</span>
          </button>
        ))}
      </nav>
      <div className="min-w-0">
        <div className="hidden border-b border-border pb-1.5 text-[11px] font-medium uppercase tracking-wide text-subtle md:grid md:grid-cols-[11rem_minmax(0,1fr)] md:gap-x-4"><span>Line</span><span className="grid grid-cols-[4.75rem_minmax(0,1fr)_auto] gap-x-2"><span>Variant</span><span>Text</span><span className="pr-1 text-right">Play · edit</span></span></div>
        {groups.map((g) => (
          <section key={g.stage} id={`stage-${g.stage}`} aria-label={stageName(g.stage)} className="scroll-mt-2">
            <h3 className="sticky top-0 z-10 -mx-1 border-b border-border bg-bg/95 px-1 py-1.5 text-sm font-semibold backdrop-blur">{stageName(g.stage)} <span className="tabular text-xs font-normal text-subtle">{g.lines.length}</span>
              {SEED_STAGES.has(g.stage) && <span className="ml-2 text-xs font-normal text-warning-fg">Seed lines from the script file. Calls use the Replies library tab.</span>}</h3>
            {g.lines.map((l) => (
              <LineRows key={l.id} api={api} line={l} edits={edits} onEdits={onEdits} editable={editable} problems={problems} changes={changes.filter((c) => c.line_id === l.id)} unlocked={unlocked.has(l.id)} onUnlock={() => onUnlock(l.id)} />
            ))}
          </section>
        ))}
      </div>
    </div>
  );
}
