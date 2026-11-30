import { reviewedFromLists } from "@/features/review/save";
import { ApiError, req, send } from "./api";
import { createMockApi } from "./objectionsMock";
import type { AnalyzeResult, CallLearning, ReviewedItem, EntryContext, EntryPatch, EvalResult, LearningRun, Library, NewEntry, ObjEntry, ObjectionsApi, SearchHit, SuggestRequest, SuggestResult, VariantStat } from "./objections";

// The real thing: Track A's /api/objections endpoints.
const real: ObjectionsApi = {
  isMock: false,
  list: (opts) => req<Library>(opts?.call_id ? `/objections?call_id=${encodeURIComponent(opts.call_id)}` : "/objections"),
  create: (b: NewEntry) => send("POST", "/objections", b) as Promise<ObjEntry>,
  update: (id: string, p: EntryPatch) => send("PATCH", `/objections/${encodeURIComponent(id)}`, p) as Promise<ObjEntry>,
  remove: async (id: string) => { await send("DELETE", `/objections/${encodeURIComponent(id)}`); },
  estimateSuggest: (r: SuggestRequest) => send("POST", "/objections/suggest", { ...r, dry_run: true }) as Promise<{ estimate_inr: number }>,
  suggest: (r: SuggestRequest) => send("POST", "/objections/suggest", r) as Promise<SuggestResult>,
  estimateEval: () => send("POST", "/objections/eval", { dry_run: true }) as Promise<{ estimate_inr: number }>,
  runEval: () => send("POST", "/objections/eval", {}) as Promise<EvalResult>,
  context: async (id: string) => {
    try {
      return await req<EntryContext>(`/objections/${encodeURIComponent(id)}/context`);
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) return null; // not from a call
      throw e;
    }
  },
  stats: async () => (await req<{ variants: VariantStat[] }>("/objections/stats")).variants,
  search: async (q: string, k = 20) =>
    (await req<{ results: SearchHit[] }>(`/objections/search?q=${encodeURIComponent(q)}&k=${k}`)).results,
  estimateAnalyze: (callId: string) => send("POST", `/learning/analyze/${encodeURIComponent(callId)}`, { dry_run: true }) as Promise<{ estimate_inr: number }>,
  analyze: (callId: string) => send("POST", `/learning/analyze/${encodeURIComponent(callId)}`, {}) as Promise<AnalyzeResult>,
  callLearning: async (callId: string) => {
    try {
      return await req<CallLearning>(`/calls/${encodeURIComponent(callId)}/learning`);
    } catch (e) {
      if (e instanceof ApiError && (e.status === 404 || e.status === 405)) return null; // not built on this server
      throw e;
    }
  },
  reviewed: async () => {
    try {
      return (await req<{ items: ReviewedItem[] }>("/objections/reviewed")).items;
    } catch (e) {
      if (!(e instanceof ApiError && (e.status === 404 || e.status === 405))) throw e;
      // An older server has no decisions list: rejected entries plus the approved ones that came from the AI or a call.
      const [rejected, approved] = await Promise.all([req<Library>("/objections?status=rejected"), req<Library>("/objections?status=approved")]);
      return reviewedFromLists(rejected.items, approved.items);
    }
  },
  runs: async () => (await req<{ runs: LearningRun[] }>("/learning/runs")).runs,
  lastEval: async () => {
    try {
      return await req<EvalResult>("/objections/eval/last");
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) return null; // nothing has run yet
      throw e;
    }
  },
};

const MOCK_KEY = "voice.ui.mock";
let mock: ObjectionsApi | null = null;
let mockVariant = "";

// Open any page with ?mock=1 to use the in-memory fake (remembered for the tab); ?mock=0 turns it off.
// ?mock=empty gives a fresh library, ?mock=slow a slow server (to see the loading skeleton).
// VITE_OBJECTIONS_MOCK=1 forces it at build time. The page shows a "Mock data" banner when it is on.
export function mockVariantWanted(): string | null {
  if (import.meta.env.VITE_OBJECTIONS_MOCK === "1") return "1";
  try {
    const q = new URLSearchParams(location.search).get("mock");
    if (q === "0") sessionStorage.removeItem(MOCK_KEY);
    else if (q) sessionStorage.setItem(MOCK_KEY, q);
    return sessionStorage.getItem(MOCK_KEY);
  } catch {
    return null;
  }
}

export function getObjectionsApi(): ObjectionsApi {
  const variant = mockVariantWanted();
  if (!variant) return real;
  if (!mock || variant !== mockVariant) {
    mockVariant = variant;
    mock = createMockApi({ empty: variant === "empty", delayMs: variant === "slow" ? 4000 : undefined });
  }
  return mock;
}
