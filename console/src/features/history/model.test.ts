import { describe, expect, it } from "vitest";
import type { CallSummary } from "@/lib/types";
import { activeFilterCount, currentTurnIndex, durationSeconds, EMPTY_FILTERS, filterCalls, formatDuration, momentsFromTurns, timingStats, turnOffsets } from "./model";

const NOW = Date.UTC(2026, 10, 26, 12, 0, 0) / 1000;
const row = (over: Partial<CallSummary>): CallSummary => ({ id: "c1", name: "Pankaj Sharma", started_at: NOW - 3600, outcome: "qualified", sub_outcome: null, score: 85, mode: "script", ...over });
const rows = [
  row({ id: "a1", name: "Pankaj Sharma" }),
  row({ id: "b2", name: "Asha Rao", outcome: "not_qualified", score: 0, started_at: NOW - 3 * 86400 }),
  row({ id: "c3", name: "Ravi", outcome: "callback", score: 55, mode: "natural", started_at: NOW - 20 * 86400 }),
  row({ id: "d4", name: "Meena", outcome: "do_not_call", score: null, started_at: NOW - 40 * 86400 }),
];
const ids = (f: Partial<typeof EMPTY_FILTERS>, sug: (id: string) => number = () => 0) => filterCalls(rows, { ...EMPTY_FILTERS, ...f }, sug, NOW).map((r) => r.id);

describe("filterCalls", () => {
  it("returns everything with no filters", () => expect(ids({})).toEqual(["a1", "b2", "c3", "d4"]));
  it("searches the lead name or the call id, case-insensitively", () => {
    expect(ids({ q: "asha" })).toEqual(["b2"]);
    expect(ids({ q: "  C3 " })).toEqual(["c3"]);
    expect(ids({ q: "nobody" })).toEqual([]);
  });
  it("filters by outcome, with 'other' covering outcomes outside the four main ones", () => {
    expect(ids({ outcomes: ["qualified", "callback"] })).toEqual(["a1", "c3"]);
    expect(ids({ outcomes: ["other"] })).toEqual(["d4"]);
  });
  it("filters by mode (a missing mode counts as script)", () => {
    expect(ids({ modes: ["natural"] })).toEqual(["c3"]);
    expect(filterCalls([row({ mode: undefined, id: "x" })], { ...EMPTY_FILTERS, modes: ["script"] }, () => 0, NOW)).toHaveLength(1);
  });
  it("filters by date range", () => {
    expect(ids({ range: "7d" })).toEqual(["a1", "b2"]);
    expect(ids({ range: "30d" })).toEqual(["a1", "b2", "c3"]);
    expect(ids({ range: "today" })).toEqual(["a1"]);
  });
  it("filters to calls that have suggestions", () => expect(ids({ hasSuggestions: true }, (id) => (id === "c3" ? 2 : 0))).toEqual(["c3"]));
  it("filters by score band and drops calls with no score when a band is chosen", () => {
    expect(ids({ score: "high" })).toEqual(["a1"]);
    expect(ids({ score: "mid" })).toEqual(["c3"]);
    expect(ids({ score: "low" })).toEqual(["b2"]);
  });
  it("filters by who made the call: the bot, a human, or both", () => {
    const mixed = [...rows, row({ id: "hc-1", name: "Rakesh call", human: true, outcome: null, score: null, mode: undefined })];
    const pick = (caller: "any" | "bot" | "human") => filterCalls(mixed, { ...EMPTY_FILTERS, caller }, () => 0, NOW).map((r) => r.id);
    expect(pick("any")).toEqual(["a1", "b2", "c3", "d4", "hc-1"]);
    expect(pick("bot")).toEqual(["a1", "b2", "c3", "d4"]);
    expect(pick("human")).toEqual(["hc-1"]);
  });
  it("a bot-only filter (outcome or score) does not match a human call", () => {
    const hc = row({ id: "hc-1", human: true, outcome: null, score: null, mode: undefined });
    expect(filterCalls([hc], { ...EMPTY_FILTERS, outcomes: ["qualified"] }, () => 0, NOW)).toEqual([]);
    expect(filterCalls([hc], { ...EMPTY_FILTERS, score: "high" }, () => 0, NOW)).toEqual([]);
    expect(filterCalls([hc], EMPTY_FILTERS, () => 0, NOW)).toHaveLength(1);
  });
  it("combines filters", () => expect(ids({ outcomes: ["qualified", "callback"], range: "7d" })).toEqual(["a1"]));
  it("counts active filters", () => {
    expect(activeFilterCount(EMPTY_FILTERS)).toBe(0);
    expect(activeFilterCount({ ...EMPTY_FILTERS, q: "x", caller: "human", outcomes: ["qualified", "callback"], range: "7d", hasSuggestions: true, score: "low" })).toBe(7);
  });
});

describe("durations", () => {
  it("computes and formats", () => {
    expect(durationSeconds(100, 172)).toBe(72);
    expect(durationSeconds(100, null)).toBeNull();
    expect(durationSeconds(100, 50)).toBeNull();
    expect(formatDuration(45)).toBe("45s");
    expect(formatDuration(192)).toBe("3m 12s");
    expect(formatDuration(605)).toBe("10m 05s");
    expect(formatDuration(null)).toBe("—");
  });
});

describe("audio sync", () => {
  const offsets = turnOffsets([{ at: 100 }, { at: 103.5 }, { at: 110 }, { at: 99 }], 100);
  it("turns timestamps into seconds from the start, never negative", () => expect(offsets).toEqual([0, 3.5, 10, 0]));
  it("finds the turn being spoken at a time", () => {
    const o = [0, 3.5, 10];
    expect(currentTurnIndex(o, 0)).toBe(0);
    expect(currentTurnIndex(o, 3.4)).toBe(0);
    expect(currentTurnIndex(o, 3.5)).toBe(1);
    expect(currentTurnIndex(o, 99)).toBe(2);
    expect(currentTurnIndex([2], 1)).toBeNull();
    expect(currentTurnIndex([], 5)).toBeNull();
  });
});

describe("momentsFromTurns", () => {
  const turns = [
    { speaker: "bot" as const, text: "Namaste", line_id: "opening", intent: null, detected: null },
    { speaker: "customer" as const, text: "bahut mehenga hai", line_id: null, intent: "objection", detected: "price" },
    { speaker: "bot" as const, text: "Samajh sakti hoon", line_id: "rebut_price_1", intent: null, detected: null },
    { speaker: "customer" as const, text: "panel kitne saal chalte hain?", line_id: null, intent: "question", detected: "warranty_general" },
    { speaker: "customer" as const, text: "haan", line_id: null, intent: "answer", detected: null },
  ];
  it("lists objections and questions with the bot line that answered each", () => {
    const m = momentsFromTurns(turns);
    expect(m.map((x) => [x.turn_index, x.kind, x.detected, x.rebuttal_line_id])).toEqual([[1, "objection", "price", "rebut_price_1"], [3, "question", "warranty_general", null]]);
  });
  it("ignores plain answers and bot turns", () => expect(momentsFromTurns(turns.slice(0, 1))).toEqual([]));
});

describe("timingStats", () => {
  it("summarises the bot's reply times", () => {
    const t = timingStats([
      { speaker: "bot", latency_ms: 400 }, { speaker: "customer", latency_ms: null }, { speaker: "bot", latency_ms: 600 },
      { speaker: "bot", latency_ms: 1000 }, { speaker: "bot", latency_ms: null },
    ])!;
    expect(t.perTurn.map((p) => p.index)).toEqual([0, 2, 3]);
    expect(t).toMatchObject({ avg: 667, max: 1000, p90: 1000 });
  });
  it("is null when nothing was measured", () => expect(timingStats([{ speaker: "bot", latency_ms: null }])).toBeNull());
});
