import { mockVariantWanted } from "@/lib/objectionsApi";
import { DEMO_EVENTS } from "./demoCall";
import { createContext, useCallback, useContext, useEffect, useReducer, useRef, useState, type ReactNode } from "react";
import { api } from "@/lib/api";
import { callStart } from "@/lib/callStart";
import type { Health, ServerEvent } from "@/lib/types";
import { callReducer, DEFAULT_OPTIONAL_STAGES, DEFAULT_STAGES, initialCallState, learningCount, outcomeFromSaved, statusOf, type CallAction, type CallState, type CallStatus } from "./callState";

export type HumanCallEvent = { id: string; status: "queued" | "transcribing" | "analysing" | "done" | "failed"; suggestions?: number };

export type LearningNote = { key: string; call_id: string; suggestions: number };

const SEEN_KEY = "voice.ui.learning.seen";
const seenCalls = (): string[] => { try { return JSON.parse(sessionStorage.getItem(SEEN_KEY) ?? "[]"); } catch { return []; } };
const DISMISSED_KEY = "call.dismissed";
const readDismissed = (): string[] => { try { return JSON.parse(sessionStorage.getItem(DISMISSED_KEY) ?? "[]"); } catch { return []; } };
const markSeen = (id: string) => { try { sessionStorage.setItem(SEEN_KEY, JSON.stringify([...seenCalls(), id].slice(-50))); } catch { /* storage unavailable */ } };

type Ctx = {
  state: CallState;
  status: CallStatus;
  health: Health | null;
  connected: boolean;
  humanCalls: Record<string, HumanCallEvent>; // the latest `human_call` event for each uploaded call, by id
  lastLearning: LearningNote | null; // the newest `learning` event not announced before (drives the toast)
  stageOrder: readonly string[]; // the controller's stage order, from /api/health
  optionalStages: readonly string[]; // stages only captured if mentioned (health, else a built-in list)
  // Called when the server says no call is running but the console still thinks one is (missed
  // call.ended): pull the latest saved call and show the Ended state.
  syncEnded: () => Promise<void>;
  dispatch: (a: CallAction) => void; // client-side actions such as { type: "reset" } (Next call)
};
const CallContext = createContext<Ctx | null>(null);

// One SSE connection for the whole app, so the live call survives switching to History and back.
// EventSource reconnects on its own; the server replays recent events on each connect and
// call.started resets the state, so a reconnect never duplicates a call.
export function CallProvider({ children }: { children: ReactNode }) {
  const [state, dispatch] = useReducer(callReducer, initialCallState, (s) => ({ ...s, dismissed: readDismissed() })); // dismissed calls survive a refresh
  const [health, setHealth] = useState<Health | null>(null);
  const [connected, setConnected] = useState(false);
  const [lastLearning, setLastLearning] = useState<LearningNote | null>(null);
  const [humanCalls, setHumanCalls] = useState<Record<string, HumanCallEvent>>({});

  // ?mock=1&demo=1: a made-up live call, to review the Call page without a phone line.
  useEffect(() => {
    if (!mockVariantWanted() || new URLSearchParams(location.search).get("demo") !== "1") return;
    DEMO_EVENTS.forEach((ev) => dispatch(ev));
  }, []);

  useEffect(() => {
    api.health().then(setHealth).catch(() => setHealth(null));
    const es = new EventSource("/api/events");
    es.onopen = () => setConnected(true);
    es.onerror = () => setConnected(false);
    es.onmessage = (m) => {
      const ev = JSON.parse(m.data) as ServerEvent;
      dispatch(ev);
      if (ev.type === "call.started") callStart.mark("started");
      if (ev.type === "turn" && ev.data.speaker === "bot") callStart.mark("firstTurn");
      if (ev.type === "human_call") setHumanCalls((m) => ({ ...m, [ev.data.id]: ev.data }));
      if (ev.type === "learning") {
        // The bus replays history on every reconnect: announce each call's result only once per tab.
        if (seenCalls().includes(ev.data.call_id)) return;
        markSeen(ev.data.call_id);
        setLastLearning({ key: `${ev.data.call_id}:${Date.now()}`, call_id: ev.data.call_id, suggestions: learningCount(ev.data) });
      }
    };
    return () => es.close();
  }, []);

  useEffect(() => { try { sessionStorage.setItem(DISMISSED_KEY, JSON.stringify(state.dismissed.slice(-50))); } catch { /* storage unavailable */ } }, [state.dismissed]);

  const stateRef = useRef(state);
  stateRef.current = state;
  const syncEnded = useCallback(async () => {
    const cur = stateRef.current;
    if (!cur.started || cur.ended) return;
    try {
      const rows = await api.calls();
      const latest = [...rows].sort((a, b) => b.started_at - a.started_at)[0];
      if (latest && !cur.outcome) {
        dispatch({ type: "outcome", data: outcomeFromSaved(await api.call(latest.id)) });
      }
    } catch {
      /* not saved yet or server hiccup: still leave the live state below */
    }
    dispatch({ type: "call.ended", data: { call_id: cur.callId ?? "" } });
  }, []);

  return (
    <CallContext.Provider value={{ state, status: statusOf(state), health, connected, humanCalls, lastLearning, stageOrder: health?.stages ?? DEFAULT_STAGES, optionalStages: health?.optional_stages ?? DEFAULT_OPTIONAL_STAGES, syncEnded, dispatch }}>
      {children}
    </CallContext.Provider>
  );
}

export function useCall(): Ctx {
  const ctx = useContext(CallContext);
  if (!ctx) throw new Error("useCall outside CallProvider");
  return ctx;
}
