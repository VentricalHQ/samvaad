import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Library as LibraryIcon } from "lucide-react";
import { ErrorState, Skeleton } from "@/design-system";
import { getObjectionsApi } from "@/lib/objectionsApi";
import type { EntryPatch, EvalResult, Library, ObjEntry, ObjKind } from "@/lib/objections";
import { ActionsMenu } from "../objections/ActionsMenu";
import { EvalDrawer, whenLabel } from "../objections/EvalDrawer";
import { GenerateDrawer } from "../objections/GenerateDrawer";
import { LeftNav, type NavTarget } from "../objections/LeftNav";
import { SearchBar } from "../objections/SearchBar";
import { TypeView } from "../objections/TypeView";
import { averageRecall, groupTypes, pct, summarize } from "../objections/model";

// What customers say that the bot RECOGNISES: examples and look-alikes per objection, intent and question topic, with search,
// add, edit and delete. (What the bot SAYS back is script content: see the Script page.)
export function RecognitionExamples({ lib, loading, error, onRetry, upsert, drop, addMany, actions }: {
  lib: Library | null; loading: boolean; error: Error | null; onRetry: () => void;
  upsert: (e: ObjEntry) => void; drop: (id: string) => void; addMany: (es: ObjEntry[]) => void;
  actions: (node: React.ReactNode) => void; // hands the header actions up to the page
}) {
  const api = useMemo(() => getObjectionsApi(), []);
  const [params, setParams] = useSearchParams();
  const [focusId, setFocusId] = useState<string | null>(null);
  const [genOpen, setGenOpen] = useState(false);
  const [evalOpen, setEvalOpen] = useState(false);
  const [last, setLast] = useState<EvalResult | null>(null);
  useEffect(() => { api.lastEval().then(setLast, () => setLast(null)); }, [api]);

  // Counts are of what the bot RECOGNISES here; the answers it says back are counted on the Script page.
  const rows = useMemo(() => (lib ? summarize(lib.items.filter((i) => i.kind === "example" || i.kind === "negative"), lib.types) : []), [lib]);
  const groups = useMemo(() => (lib ? groupTypes(lib.types, lib.groups) : { objections: [], intents: [], questions: [] }), [lib]);
  const summaries = (names: string[]) => names.map((n) => rows.find((r) => r.type === n)!).filter(Boolean);

  // Where we are lives in the URL (?type=price&kind=negative), so links and Back work.
  const typeParam = params.get("type");
  const type = lib ? (typeParam && lib.types.includes(typeParam) ? typeParam : lib.types[0]) : null;
  const kindParam = params.get("kind");
  const kind: ObjKind = kindParam === "negative" ? "negative" : "example";
  const target: NavTarget | null = type ? { view: "type", type: type } : null;
  const setQuery = (patch: Record<string, string | null>) => setParams((p) => { const n = new URLSearchParams(p); for (const [k, v] of Object.entries(patch)) v === null ? n.delete(k) : n.set(k, v); return n; }, { replace: true });

  // Choosing a search result: open its type, then ring the entry and scroll to it.
  const jump = (e: ObjEntry) => { setQuery({ type: e.type, kind: e.kind === "negative" ? "negative" : null }); setFocusId(e.id); window.setTimeout(() => setFocusId(null), 3500); };

  const create = async (t: string, k: ObjKind, text: string) => upsert(await api.create({ type: t, kind: k, text }));
  const change = async (id: string, patch: EntryPatch) => { const e = await api.update(id, patch); if (e.status === "rejected") drop(id); else upsert(e); };
  const remove = async (id: string) => { await api.remove(id); drop(id); };
  const avg = last ? averageRecall(last) : null;

  // The page header carries the actions: generate suggestions and run the test.
  useEffect(() => {
    actions(
      <div className="flex flex-col items-start gap-1 sm:items-end">
        <ActionsMenu disabled={!lib} onGenerate={() => setGenOpen(true)} onRunTest={() => setEvalOpen(true)} />
        {last && avg !== null && <button type="button" onClick={() => setEvalOpen(true)} className="text-xs text-muted underline-offset-2 hover:text-text hover:underline">Last test {whenLabel(last.ran_at)} · average recall {pct(avg)}</button>}
      </div>,
    );
    return () => actions(null);
  }, [lib, last]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="space-y-4">
      <SearchBar api={api} onJump={jump} />
      {loading && <div className="space-y-3" aria-busy="true" aria-label="Loading the examples">{Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-10 w-full" />)}</div>}
      {error && <ErrorState error={error} onRetry={onRetry} />}
      {lib && type && (
        <>
          {lib.items.length === 0 && (
            <div className="flex items-start gap-3 rounded-card border border-dashed border-border bg-surface p-4">
              <LibraryIcon className="mt-0.5 h-5 w-5 shrink-0 text-subtle" />
              <p className="text-sm text-muted">No examples yet. Pick a type on the left and add a few customer phrasings, or generate suggestions and approve the good ones in Review.</p>
            </div>
          )}
          <div className="grid gap-6 lg:grid-cols-[260px_minmax(0,1fr)] lg:items-start">
            <LeftNav hideInbox target={target!} onNavigate={(t) => setQuery({ type: t.type, kind: null })} inboxCount={0} objections={summaries(groups.objections)} intents={summaries(groups.intents)} questions={summaries(groups.questions)} />
            <TypeView key={type} kinds={["example", "negative"]} type={type} tab={kind} onTab={(k) => setQuery({ kind: k === "negative" ? "negative" : null })} items={lib.items} flows={lib.flows} stats={null} focusId={focusId} onCreate={create} onChange={change} onDelete={remove} />
          </div>
          <GenerateDrawer api={api} open={genOpen} onClose={() => setGenOpen(false)} types={groups.objections} initialType={type && groups.objections.includes(type) ? type : groups.objections[0]} onAdded={addMany} onOpenInbox={() => setQuery({ tab: null, type: null, kind: null })} />
        </>
      )}
      <EvalDrawer api={api} open={evalOpen} onClose={() => setEvalOpen(false)} result={last} onResult={setLast} />
    </div>
  );
}
