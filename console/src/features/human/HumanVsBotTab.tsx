import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Check, Copy } from "lucide-react";
import { Button, Card, StatusPill } from "@/design-system";
import { getObjectionsApi } from "@/lib/objectionsApi";
import type { HcComparison, HcRecord } from "@/lib/humanCalls";
import type { ObjEntry, TypeGroups } from "@/lib/objections";
import { CONVERT_HINT, WrittenAs } from "../objections/Converted";
import { groupTypes, typeLabel } from "../objections/model";
import { verdict, verdictCounts } from "./model";

const select = "h-9 w-full rounded-input border border-border bg-surface px-3 text-sm text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60 sm:max-w-xs";

// "Use the human's wording": a form with the human's line filled in. It saves a PROPOSED answer (not live): the claims check
// can refuse it (shown here), and it waits for a final approval in Review.
function Compose({ item, groups, onClose }: { item: HcComparison; groups: TypeGroups; onClose: () => void }) {
  const api = useMemo(() => getObjectionsApi(), []);
  const [type, setType] = useState(item.type);
  const [text, setText] = useState(item.human_line);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<ObjEntry | null>(null);
  const save = async () => {
    setBusy(true);
    setError(null);
    try { setSaved(await api.create({ type, kind: "rebuttal", text: text.trim(), status: "suggested" })); }
    catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  };
  const all = [...groups.objections, ...groups.intents, ...groups.questions];
  const options = all.includes(item.type) ? all : [item.type, ...all];

  if (saved) {
    return (
      <div role="status" className="space-y-2 rounded-input border border-success-fg/30 bg-success-bg/40 p-3 text-sm">
        <p className="font-medium text-success-fg">Saved as a proposed answer for {typeLabel(type)}.</p>
        <p className="break-words text-text">“{saved.text}”</p>
        <WrittenAs entry={saved} />
        <p className="text-xs text-muted">The bot will not say it until you approve it in Review.</p>
        <div className="flex gap-2">
          <Link to="/review" className="inline-flex h-8 items-center rounded-input bg-accent px-3 text-sm font-medium text-accent-fg hover:bg-accent-hover">Open Review</Link>
          <Button size="sm" variant="secondary" onClick={onClose}>Done</Button>
        </div>
      </div>
    );
  }
  return (
    <div className="space-y-3 rounded-input border border-border bg-surface-2/40 p-3">
      <label className="block space-y-1"><span className="block text-xs font-medium text-muted">Answer for</span>
        <select value={type} onChange={(e) => setType(e.target.value)} className={select}>{options.map((t) => <option key={t} value={t}>{typeLabel(t)}</option>)}</select>
      </label>
      <label className="block space-y-1"><span className="block text-xs font-medium text-muted">Wording (edit it before you propose it)</span>
        <textarea value={text} rows={3} onChange={(e) => { setText(e.target.value); if (error) setError(null); }} className="w-full rounded-input border border-border bg-surface px-3 py-2 text-sm text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60" />
      </label>
      <p className="text-xs text-muted">{CONVERT_HINT} Saved as a proposed answer. No prices, savings, discounts or numbers: the claims check refuses those.</p>
      {error && <p role="alert" className="text-xs text-danger-fg">{error}</p>}
      <div className="flex gap-2">
        <Button size="sm" loading={busy} disabled={!text.trim()} onClick={() => void save()}>Propose this answer</Button>
        <Button size="sm" variant="secondary" disabled={busy} onClick={onClose}>Cancel</Button>
      </div>
    </div>
  );
}

function Copyable({ text }: { text: string }) {
  const [done, setDone] = useState(false);
  return (
    <li className="flex items-start gap-3 py-2 text-sm">
      <span className="min-w-0 flex-1 break-words text-text">“{text}”</span>
      <button type="button" aria-label="Copy this phrase" title="Copy" onClick={async () => { try { await navigator.clipboard.writeText(text); setDone(true); setTimeout(() => setDone(false), 1500); } catch { /* clipboard blocked */ } }}
        className="rounded-md p-1.5 text-subtle hover:bg-surface-2 hover:text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
        {done ? <Check className="h-4 w-4 text-success-fg" /> : <Copy className="h-4 w-4" />}
      </button>
    </li>
  );
}

// Human vs bot: for every objection or question in the call, what the human said next to what our bot would say now,
// with a verdict, plus the phrases that built rapport and are worth copying.
export function HumanVsBotTab({ rec }: { rec: HcRecord }) {
  const api = useMemo(() => getObjectionsApi(), []);
  const [groups, setGroups] = useState<TypeGroups>({ objections: [], intents: [], questions: [] });
  const [open, setOpen] = useState<number | null>(null);
  useEffect(() => { api.list().then((lib) => setGroups(groupTypes(lib.types, lib.groups)), () => { /* the form still works with the one type */ }); }, [api]);
  const a = rec.analysis;

  if (!a) return <p className="py-8 text-center text-sm text-subtle">{rec.status === "failed" ? "This call could not be read, so there is nothing to compare." : "The comparison appears once the call has been read."}</p>;
  const counts = verdictCounts(a.bot_comparison);

  return (
    <div className="space-y-4">
      <Card className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-xs font-medium uppercase tracking-wide text-subtle">Human vs our bot</h3>
          <div className="flex flex-wrap gap-1.5 text-xs">
            <StatusPill tone="warning" className="normal-case">{counts.human_better} human better</StatusPill>
            <StatusPill tone="success" className="normal-case">{counts.bot_better} bot better</StatusPill>
            <StatusPill tone="neutral" className="normal-case">{counts.similar} about the same</StatusPill>
          </div>
        </div>
        {a.bot_comparison.length === 0 ? <p className="text-sm text-muted">No objections or questions to compare in this call.</p> : (
          <ul className="space-y-4">
            {a.bot_comparison.map((c) => {
              const v = verdict(c.verdict);
              return (
                <li key={c.turn_index} className="space-y-3 rounded-card border border-border p-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <StatusPill tone={c.kind === "objection" ? "warning" : "info"} className="normal-case">{typeLabel(c.type)}</StatusPill>
                    <span className="text-xs text-muted">{c.kind === "objection" ? "Objection" : "Question"}</span>
                    <Link to={{ search: `?tab=conversation&turn=${c.turn_index}` }} className="tabular text-xs text-accent underline-offset-2 hover:underline">turn {c.turn_index + 1}</Link>
                    <StatusPill tone={v.tone} className="ml-auto normal-case">{v.label}</StatusPill>
                  </div>
                  <div className="grid gap-3 md:grid-cols-2">
                    <div className="space-y-1 rounded-input bg-surface-2/50 p-3">
                      <p className="text-[11px] font-medium uppercase tracking-wide text-subtle">The human said</p>
                      <p className="break-words text-sm text-text">{c.human_line}</p>
                    </div>
                    <div className="space-y-1 rounded-input bg-surface-2/50 p-3">
                      <p className="text-[11px] font-medium uppercase tracking-wide text-subtle">Our bot would say</p>
                      <p className="break-words text-sm text-text">{c.bot_line || <span className="text-subtle">No approved line for this yet</span>}</p>
                    </div>
                  </div>
                  {open === c.turn_index ? <Compose item={c} groups={groups} onClose={() => setOpen(null)} /> : (
                    <Button size="sm" variant="secondary" onClick={() => setOpen(c.turn_index)}>Use human's wording</Button>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </Card>

      <Card className="space-y-1">
        <h3 className="text-xs font-medium uppercase tracking-wide text-subtle">Rapport phrases worth copying</h3>
        <p className="text-xs text-muted">Short lines the caller used to put the customer at ease.</p>
        {a.rapport_phrases.length === 0 ? <p className="py-2 text-sm text-muted">None stood out in this call.</p> : <ul className="divide-y divide-border">{a.rapport_phrases.map((p, i) => <Copyable key={i} text={p} />)}</ul>}
      </Card>
    </div>
  );
}
