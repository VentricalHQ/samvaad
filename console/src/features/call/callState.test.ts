import { afterEach, describe, expect, it, vi } from "vitest";
import { aiTurnCounts, learningCount, callReducer, callSeconds, currentStage, DEFAULT_OPTIONAL_STAGES, initialCallState, latencyStats, outcomeFromSaved, reachedStages, statusOf } from "./callState";
import type { ServerEvent, Turn } from "@/lib/types";

const turn = (index: number, over: Partial<Turn> = {}): ServerEvent => ({
  type: "turn",
  data: { index, speaker: "bot", text: "hi", at: 1, sentiment: null, interrupted: false, latency_ms: null, line_id: null, ...over },
});
const run = (evs: ServerEvent[]) => evs.reduce(callReducer, initialCallState);

describe("callReducer", () => {
  it("call.started resets the previous call", () => {
    const s = run([
      { type: "call.started", data: { call_id: "a", lead_name: "A" } },
      turn(0),
      { type: "call.started", data: { call_id: "b", lead_name: "B" } },
    ]);
    expect(s.callId).toBe("b");
    expect(s.turns).toHaveLength(0);
    expect(statusOf(s)).toBe("on_call");
  });

  it("a turn with the same index replaces the earlier one", () => {
    const s = run([turn(0), turn(0, { interrupted: true })]);
    expect(s.turns).toHaveLength(1);
    expect(s.turns[0].interrupted).toBe(true);
  });

  it("customer turn clears the partial text", () => {
    const s = run([{ type: "partial", data: { text: "haan" } }, turn(0, { speaker: "customer" })]);
    expect(s.partial).toBe("");
  });

  it("latency stats merge turn values and latency events", () => {
    const s = run([
      turn(0, { latency_ms: 400 }),
      turn(1),
      { type: "latency", data: { turn_index: 1, ms: 800 } },
    ]);
    expect(latencyStats(s)).toEqual({ avg: 600, max: 800 });
  });

  it("keeps every distinct error and ignores an immediate repeat", () => {
    const e = (message: string): ServerEvent => ({ type: "error", data: { message } });
    const s = run([e("speech failed: 403"), e("speech failed: 403"), e("audio stream ended unexpectedly")]);
    expect(s.errors).toEqual(["speech failed: 403", "audio stream ended unexpectedly"]);
    const next = run([e("x"), { type: "call.started", data: { call_id: "b", lead_name: "B" } }]);
    expect(next.errors).toEqual([]);
  });

  it("a handed-over call that ends is Ended, not Handover (End call must go away)", () => {
    const s = run([
      { type: "call.started", data: { call_id: "a", lead_name: "A" } },
      { type: "handover", data: {} },
      { type: "call.ended", data: { call_id: "a" } },
    ]);
    expect(statusOf(s)).toBe("ended");
    expect(s.handover).toBe(true);
  });

  it("outcomeFromSaved fills the outcome from a saved call", () => {
    const o = outcomeFromSaved({
      call_id: "a", lead_name: "A", started_at: 1, ended_at: 2, fields: {}, flags: [], outcome: "handover",
      sub_outcome: "Technical issue", lead_score: 0, summary: null, cost_inr: 0.5, turns: [],
    });
    expect(o).toEqual({ outcome: "handover", sub_outcome: "Technical issue", lead_score: 0, summary: null, cost_inr: 0.5 });
  });

  it("status follows handover and end", () => {
    const started = run([{ type: "call.started", data: { call_id: "a", lead_name: "A" } }]);
    expect(statusOf(callReducer(started, { type: "handover", data: {} }))).toBe("handover");
    expect(statusOf(callReducer(started, { type: "call.ended", data: { call_id: "a" } }))).toBe("ended");
  });
});

describe("timer, reset and stages", () => {
  afterEach(() => vi.useRealTimers());

  it("times the call from call.started and freezes it at call.ended", () => {
    vi.useFakeTimers();
    vi.setSystemTime(1_000_000);
    let s = run([{ type: "call.started", data: { call_id: "a", lead_name: "A" } }]);
    expect(callSeconds(s, 1_000_000 + 65_000)).toBe(65);
    vi.setSystemTime(1_000_000 + 90_000);
    s = callReducer(s, { type: "call.ended", data: { call_id: "a" } });
    expect(callSeconds(s, 1_000_000 + 500_000)).toBe(90);
  });

  it("an SSE replay of the same call keeps the original start time", () => {
    vi.useFakeTimers();
    vi.setSystemTime(5_000);
    const first = run([{ type: "call.started", data: { call_id: "a", lead_name: "A" } }]);
    vi.setSystemTime(60_000);
    const again = callReducer(first, { type: "call.started", data: { call_id: "a", lead_name: "A" } });
    expect(again.startedAtMs).toBe(5_000);
  });

  it("reset (Next call) returns to the idle state", () => {
    const s = run([{ type: "call.started", data: { call_id: "a", lead_name: "A" } }, turn(0)]);
    const r = callReducer(s, { type: "reset" });
    expect(statusOf(r)).toBe("idle");
    expect(r.turns).toHaveLength(0);
  });

  it("the stepper shows reached stages plus the next one only", () => {
    expect(reachedStages({}).map((x) => x.stage)).toEqual(["opening"]);
    const rows = reachedStages({ opening: "passed", interest: "passed", pitch: "pending" });
    expect(rows.map((x) => x.stage)).toEqual(["opening", "interest", "pitch", "bill"]);
    expect(rows[3].status).toBe("pending");
  });
});

describe("stage order from the server, mode and AI turns", () => {
  it("follows the order it is given, not a built-in one", () => {
    const order = ["opening", "location", "discom", "bill"];
    expect(reachedStages({ opening: "passed", location: "pending" }, order).map((x) => x.stage)).toEqual(["opening", "location", "discom"]);
    expect(currentStage({ discom: "pending", location: "pending" }, order)).toBe("discom");
  });

  it("the default order has location before discom", () => {
    const names = reachedStages({ discom: "pending" }).map((x) => x.stage);
    expect(names.indexOf("location")).toBeLessThan(names.indexOf("discom"));
  });

  it("call.started carries the conversation mode", () => {
    expect(run([{ type: "call.started", data: { call_id: "a", lead_name: "A", mode: "natural" } }]).mode).toBe("natural");
    expect(run([{ type: "call.started", data: { call_id: "a", lead_name: "A" } }]).mode).toBeNull();
  });

  it("counts AI-written turns and script fallbacks live, and prefers the server totals at the end", () => {
    let s = run([turn(0, { generated: true }), turn(1, { generated: true }), turn(2, { fallback: true }), turn(3, { speaker: "customer" })]);
    expect(aiTurnCounts(s)).toEqual({ generated: 2, fallback: 1 });
    s = callReducer(s, { type: "outcome", data: { outcome: "qualified", sub_outcome: null, lead_score: 1, summary: null, cost_inr: 0, generated_turns: 5, fallback_turns: 2 } });
    expect(aiTurnCounts(s)).toEqual({ generated: 2, fallback: 1 }); // not ended yet: still live counts
    s = callReducer(s, { type: "call.ended", data: { call_id: "a" } });
    expect(aiTurnCounts(s)).toEqual({ generated: 5, fallback: 2 });
  });
});

describe("optional stages", () => {
  const order = ["opening", "bill", "name_match", "discom", "roof_area", "slot", "close"];
  const optional = ["name_match", "discom"];

  it("the fallback optional list is DISCOM, name match, timeline and finance", () => {
    expect([...DEFAULT_OPTIONAL_STAGES].sort()).toEqual(["discom", "finance", "name_match", "timeline"]);
  });

  it("never treats an optional stage as the current one, even if the server marks it pending", () => {
    expect(currentStage({ bill: "passed", discom: "pending" }, order, optional)).toBeNull();
    expect(currentStage({ bill: "pending", discom: "pending" }, order, optional)).toBe("bill");
  });

  it("the stepper skips an unfilled optional stage as the 'next' one", () => {
    const rows = reachedStages({ opening: "passed", bill: "passed" }, order, optional, () => false);
    // next required stage after bill is roof_area; optional ones in between are shown muted, not as next
    expect(rows.map((r) => r.stage)).toEqual(["opening", "bill", "name_match", "discom", "roof_area"]);
    expect(rows.find((r) => r.stage === "roof_area")?.optional).toBe(false);
    expect(rows.filter((r) => r.optional).map((r) => r.stage)).toEqual(["name_match", "discom"]);
  });

  it("shows a captured optional stage that lies beyond the reached range", () => {
    const rows = reachedStages({ opening: "pending" }, order, optional, (s) => s === "discom");
    expect(rows.map((r) => r.stage)).toContain("discom");
  });

  it("an optional stage's published status is ignored: it is never pending or failed", () => {
    const rows = reachedStages({ opening: "passed", bill: "passed", discom: "failed", name_match: "pending" }, order, optional, () => false);
    for (const r of rows.filter((x) => x.optional)) expect(r.status).toBe("skipped");
  });

  it("an optional stage that captured something is passed", () => {
    const rows = reachedStages({ opening: "passed", bill: "passed" }, order, optional, (s) => s === "discom");
    expect(rows.find((r) => r.stage === "discom")?.status).toBe("passed");
  });
});

describe("human_call event", () => {
  it("does not change the call on screen", () => {
    const s = run([{ type: "call.started", data: { call_id: "a", lead_name: "A" } }, turn(0)]);
    expect(callReducer(s, { type: "human_call", data: { id: "hc-1", status: "transcribing" } })).toBe(s);
  });
});

describe("learning event", () => {
  it("does not change the call state", () => {
    const s = run([{ type: "call.started", data: { call_id: "a", lead_name: "A" } }, turn(0)]);
    expect(callReducer(s, { type: "learning", data: { call_id: "a", suggestions: 2 } })).toBe(s);
  });
  it("learningCount takes a count, or the length of a list, and never goes negative or NaN", () => {
    expect(learningCount({ call_id: "a", suggestions: 3 })).toBe(3);
    expect(learningCount({ call_id: "a", suggestions: [1, 2] })).toBe(2);
    expect(learningCount({ call_id: "a", suggestions: -1 })).toBe(0);
    expect(learningCount({ call_id: "a" } as never)).toBe(0);
  });
});

describe("a dismissed call is not shown again", () => {
  const started = (id: string): ServerEvent => ({ type: "call.started", data: { call_id: id, lead_name: "A", mode: "script" } });
  const turn = (i: number): ServerEvent => ({ type: "turn", data: { index: i, speaker: "bot", text: "hi", at: 0, sentiment: null, interrupted: false, latency_ms: null, line_id: null } as never });
  const replay: ServerEvent[] = [started("c1"), turn(0), { type: "call.ended", data: { call_id: "c1" } }];
  const afterNext = () => callReducer(run(replay), { type: "reset" });

  it("ignores the replay of the call after Next call", () => {
    const s = replay.reduce(callReducer, afterNext());
    expect(statusOf(s)).toBe("idle");
    expect(s.turns).toEqual([]);
    expect(s.dismissed).toEqual(["c1"]);
  });
  it("shows a new call that follows the replay, and keeps what was dismissed", () => {
    const s = [...replay, started("c2"), turn(0)].reduce(callReducer, afterNext());
    expect(s.callId).toBe("c2");
    expect(s.turns).toHaveLength(1);
    expect(s.ignoring).toBe(false);
    expect(s.dismissed).toEqual(["c1"]);
  });
  it("still shows a call that was never dismissed, and the same call after a reconnect", () => {
    const s = run([started("c1"), turn(0), started("c1"), turn(0)]);
    expect(s.callId).toBe("c1");
    expect(s.turns).toHaveLength(1);
  });
});
