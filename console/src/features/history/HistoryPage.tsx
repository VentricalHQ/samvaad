import { useCallback, useEffect, useMemo, useState } from "react";
import { Navigate, useParams, useSearchParams } from "react-router-dom";
import { History } from "lucide-react";
import { PageContainer } from "@/components/PageContainer";
import { useCall } from "@/features/call/CallProvider";
import { api } from "@/lib/api";
import { getObjectionsApi } from "@/lib/objectionsApi";
import type { CallSummary } from "@/lib/types";
import { getHumanCallsApi } from "@/lib/humanCallsApi";
import type { HcItem } from "@/lib/humanCalls";
import { HumanCallDetail } from "../human/HumanCallDetail";
import { applyEvent, historyRow, isHumanCallId, isTerminal } from "../human/model";
import { CallDetail } from "./CallDetail";
import { CallList } from "./CallList";
import { EMPTY_FILTERS, filterCalls, type HistoryFilters } from "./model";

// History as master and detail: the call list on the left (search and filters), the chosen call on the right.
// /history/:callId is a real address, so a call can be linked to; on a phone the list and the call are two screens.
export function HistoryPage() {
  const { callId } = useParams();
  const { state, humanCalls } = useCall();
  const [params] = useSearchParams();
  const [rows, setRows] = useState<CallSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [filters, setFilters] = useState<HistoryFilters>(EMPTY_FILTERS);
  const [human, setHuman] = useState<HcItem[]>([]);
  const [fromRuns, setFromRuns] = useState<Map<string, number>>(new Map());

  // Reload when a call finishes so a just-ended call shows up without a refresh.
  useEffect(() => {
    api.calls().then((r) => setRows([...r].sort((a, b) => b.started_at - a.started_at)), (e: Error) => setError(e.message));
  }, [state.ended, state.callId]);

  // Uploaded human calls sit in the same list. A `human_call` event moves a row's status at once; a reload follows when one
  // finishes, and polling covers a missed event while any is still running.
  const loadHuman = useCallback(() => { getHumanCallsApi().list().then(setHuman, () => setHuman([])); }, []);
  useEffect(loadHuman, [loadHuman]);
  useEffect(() => {
    setHuman((list) => list.map((it) => { const ev = humanCalls[it.id]; return ev ? applyEvent(it, ev) : it; }));
    if (Object.values(humanCalls).some((e) => isTerminal(e.status))) loadHuman();
  }, [humanCalls, loadHuman]);
  const humanBusy = human.some((i) => !isTerminal(i.status));
  useEffect(() => {
    if (!humanBusy) return;
    const t = setInterval(loadHuman, 3000);
    return () => clearInterval(t);
  }, [humanBusy, loadHuman]);

  // Older servers do not put a suggestion count on each call: take it from the learning runs instead (newest run wins).
  useEffect(() => {
    getObjectionsApi().runs().then((runs) => {
      const m = new Map<string, number>();
      for (const r of runs) if (r.status === "ok" && !m.has(r.call_id)) m.set(r.call_id, r.suggestions);
      setFromRuns(m);
    }, () => setFromRuns(new Map()));
  }, []);

  const suggestionsOf = useMemo(() => {
    const own = new Map((rows ?? []).filter((r) => typeof r.suggestions === "number").map((r) => [r.id, r.suggestions as number]));
    return (id: string) => own.get(id) ?? fromRuns.get(id) ?? 0;
  }, [rows, fromRuns]);

  // Bot calls and uploaded human calls, newest first.
  const all = useMemo(() => (rows ? [...rows, ...human.map(historyRow)].sort((a, b) => b.started_at - a.started_at) : null), [rows, human]);
  const shown = useMemo(() => (all ? filterCalls(all, filters, suggestionsOf, Date.now() / 1000) : []), [all, filters, suggestionsOf]);

  // The old link form, /history?call=ID&turn=N, still works: send it to the new address.
  const legacy = params.get("call");
  if (!callId && legacy) {
    const rest = new URLSearchParams(params);
    rest.delete("call");
    const qs = rest.toString();
    return <Navigate to={`/history/${encodeURIComponent(legacy)}${qs ? `?${qs}` : ""}`} replace />;
  }

  return (
    // Desktop: locked to the window, the list and the call each scroll on their own. Phone: one screen at a time.
    <PageContainer className="flex w-full flex-1 flex-col lg:min-h-0 lg:py-4">
      {error && <p role="alert" className="mb-3 text-sm text-danger-fg">Could not load the calls: {error}</p>}
      <div className="grid min-h-0 gap-4 lg:flex-1 lg:grid-cols-[380px_minmax(0,1fr)] lg:grid-rows-[minmax(0,1fr)]">
        <div className={callId ? "hidden lg:block lg:min-h-0" : "lg:min-h-0"}>
          <CallList rows={all} loading={all === null && !error} shown={shown} filters={filters} onFilters={setFilters} suggestionsOf={suggestionsOf} />
        </div>
        <section className={callId ? "min-w-0 lg:min-h-0" : "hidden min-w-0 lg:block lg:min-h-0"} aria-label="Call details">
          {callId ? (
            isHumanCallId(callId) ? <HumanCallDetail key={callId} id={callId} onDeleted={(gone) => { setHuman((l) => l.filter((x) => x.id !== gone)); loadHuman(); }} /> : <CallDetail key={callId} id={callId} />
          ) : (
            <div className="flex h-full min-h-[320px] flex-col items-center justify-center rounded-card border border-dashed border-border bg-surface px-6 py-16 text-center">
              <History className="mb-3 h-7 w-7 text-subtle" aria-hidden />
              <p className="text-sm font-medium text-text">Select a call</p>
              <p className="mt-1 max-w-sm text-sm text-muted">Pick a call on the left to see its conversation, the lead it produced, what it taught the library and how it ran.</p>
            </div>
          )}
        </section>
      </div>
    </PageContainer>
  );
}
