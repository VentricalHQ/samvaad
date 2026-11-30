import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { ErrorState, Skeleton } from "@/design-system";
import { useCall } from "@/features/call/CallProvider";
import { getObjectionsApi } from "@/lib/objectionsApi";
import type { EntryPatch, ObjKind } from "@/lib/objections";
import { cn } from "@/lib/cn";
import { TypeView } from "../objections/TypeView";
import { groupTypes, summarize, typeLabel } from "../objections/model";
import { useLibrary } from "../objections/useLibrary";
import { replyUse } from "./replies";

const SPOKEN: ObjKind[] = ["rebuttal", "reassure"];

// What the bot SAYS back: the library's approved objection replies, reassurances and Q&A answers, for one script major version.
// These (not the seed lines in the script file) are what calls use, and they are edited here with the same checks as before.
export function RepliesLibrary({ major }: { major: number | null }) {
  const api = useMemo(() => getObjectionsApi(), []);
  const library = useLibrary(api);
  const { lastLearning } = useCall();
  const [params, setParams] = useSearchParams();
  const [scope, setScope] = useState<"script" | "all">("script");
  useEffect(() => { if (lastLearning) library.refresh(); }, [lastLearning?.key]); // eslint-disable-line react-hooks/exhaustive-deps

  const lib = library.state.status === "ready" ? library.state.lib : null;
  // What the controller would use for this script major: tagged replies for it, untagged seeds only where nothing tagged overrides them, and
  // console-written replies everywhere. "All replies" shows every row, labelled, with the ones not in use greyed.
  const use = useMemo(() => replyUse(lib?.items ?? [], major), [lib, major]);
  const items = useMemo(() => (lib ? lib.items.filter((i) => scope === "all" || !SPOKEN.includes(i.kind) || use(i).applies) : []), [lib, scope, use]);
  const rows = useMemo(() => (lib ? summarize(items.filter((i) => SPOKEN.includes(i.kind)), lib.types) : []), [lib, items]);
  const groups = useMemo(() => (lib ? groupTypes(lib.types, lib.groups) : { objections: [], intents: [], questions: [] }), [lib]);
  const summaries = (names: string[]) => names.map((n) => rows.find((r) => r.type === n)!).filter(Boolean);

  const typeParam = params.get("type");
  const type = lib ? (typeParam && lib.types.includes(typeParam) ? typeParam : lib.types[0]) : null;
  const kindParam = params.get("kind") === "reassure" ? "reassure" : "rebuttal";
  const setQuery = (patch: Record<string, string | null>) => setParams((p) => { const n = new URLSearchParams(p); for (const [k, v] of Object.entries(patch)) v === null ? n.delete(k) : n.set(k, v); return n; }, { replace: true });

  const create = async (t: string, k: ObjKind, text: string) => library.upsert(await api.create({ type: t, kind: k, text }));
  const change = async (id: string, patch: EntryPatch) => { const e = await api.update(id, patch); if (e.status === "rejected") library.drop(id); else library.upsert(e); };
  const remove = async (id: string) => { await api.remove(id); library.drop(id); };

  const seg = (on: boolean) => cn("rounded-pill border px-2.5 py-0.5 text-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring", on ? "border-accent bg-accent-soft font-medium text-accent" : "border-border bg-surface text-muted hover:text-text");
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-card border border-border bg-surface px-4 py-3 text-sm">
        <p className="min-w-0 flex-1 text-muted"><span className="font-medium text-text">Replies library.</span> The approved replies calls use for objections, reassurance and Q&amp;A: by default the ones script {major ?? "this version"} would use; “All replies” also shows the rest, greyed. The lines under “Objection replies” and “Q&amp;A answers” in Lines are only the script file's seed lines.</p>
        {major != null && (
          <div role="group" aria-label="Which replies" className="flex items-center gap-1">
            <button type="button" aria-pressed={scope === "script"} onClick={() => setScope("script")} className={seg(scope === "script")}>Used by {major}.x</button>
            <button type="button" aria-pressed={scope === "all"} onClick={() => setScope("all")} className={seg(scope === "all")}>All replies</button>
          </div>
        )}
      </div>
      {library.state.status === "loading" && <div className="space-y-3" aria-busy="true" aria-label="Loading the replies">{Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-10 w-full" />)}</div>}
      {library.state.status === "error" && <ErrorState error={library.state.error} onRetry={library.reload} />}
      {lib && type && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <label htmlFor="reply-type" className="text-muted">Replies for</label>
            <select id="reply-type" value={type} onChange={(e) => setQuery({ type: e.target.value, kind: null })} className="h-9 min-w-[16rem] max-w-full rounded-input border border-border bg-surface px-2 text-sm">
              {([["Objections", groups.objections], ["Intents", groups.intents], ["Questions", groups.questions]] as const).map(([label, names]) => names.length > 0 && (
                <optgroup key={label} label={label}>{summaries(names).map((r) => <option key={r.type} value={r.type}>{typeLabel(r.type)} ({r.total})</option>)}</optgroup>
              ))}
            </select>
          </div>
          <TypeView key={type} kinds={SPOKEN} type={type} tab={kindParam} onTab={(k) => setQuery({ kind: k === "reassure" ? "reassure" : null })} items={items} flows={lib.flows} stats={null} focusId={null} onCreate={create} onChange={change} onDelete={remove} noteFor={(e) => (SPOKEN.includes(e.kind) ? use(e) : null)} />
        </div>
      )}
    </div>
  );
}
