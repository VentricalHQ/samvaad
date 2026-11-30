import { describe, expect, it } from "vitest";
import type { HcItem, HcRecord } from "@/lib/humanCalls";
import { applyEvent, checkFile, contextFromHuman, formatSize, historyRow, humanOutcome, isHumanCallId, isTerminal, mapTurns, MAX_BYTES, offsetsOf, statusLabel, stepOf, stripExt, toEpochSeconds, verdict, verdictCounts } from "./model";

const item = (over: Partial<HcItem> = {}): HcItem => ({
  id: "hc-1", filename: "Rakesh_call_12nov.mp3", status: "done", created_at: "2026-11-26T10:00:00.000000+00:00", duration_s: 192, estimate_inr: 2.1, cost_inr: 2.0, suggestions: 3, outcome: "meeting_booked", error: null, ...over,
});

describe("checkFile", () => {
  it("accepts mp3, wav and m4a, whatever the letter case", () => {
    for (const n of ["a.mp3", "a.WAV", "call 1.M4A"]) expect(checkFile({ name: n, size: 1000 })).toBeNull();
  });
  it("refuses other formats, no extension, empty and oversize files with a reason", () => {
    expect(checkFile({ name: "notes.txt", size: 10 })).toMatch(/mp3, wav or m4a/);
    expect(checkFile({ name: "audio", size: 10 })).toMatch(/mp3, wav or m4a/);
    expect(checkFile({ name: "a.mp3", size: 0 })).toMatch(/empty/);
    expect(checkFile({ name: "a.mp3", size: MAX_BYTES + 1 })).toMatch(/over 50 MB/);
    expect(checkFile({ name: "a.mp3", size: MAX_BYTES })).toBeNull();
  });
  it("formats sizes", () => {
    expect(formatSize(300)).toBe("1 KB");
    expect(formatSize(2048)).toBe("2 KB");
    expect(formatSize(5.5 * 1024 * 1024)).toBe("5.5 MB");
  });
});

describe("progress", () => {
  it("orders the steps and flags a failure", () => {
    expect(["queued", "transcribing", "analysing", "done"].map((s) => stepOf(s as never))).toEqual([0, 1, 2, 3]);
    expect(stepOf("failed")).toBe(-1);
  });
  it("knows which statuses are final", () => {
    expect(isTerminal("done") && isTerminal("failed")).toBe(true);
    expect(isTerminal("queued") || isTerminal("transcribing") || isTerminal("analysing")).toBe(false);
  });
  it("names each status in plain words", () => {
    expect(statusLabel("transcribing")).toBe("Transcribing the call");
    expect(statusLabel("analysing")).toBe("Reading it for lessons");
  });
  it("applies a human_call event to the matching item only, taking the suggestion count on done", () => {
    const base = item({ status: "analysing", suggestions: 0 });
    expect(applyEvent(base, { id: "hc-1", status: "done", suggestions: 4 })).toMatchObject({ status: "done", suggestions: 4 });
    expect(applyEvent(base, { id: "hc-1", status: "transcribing" })).toMatchObject({ status: "transcribing", suggestions: 0 });
    expect(applyEvent(base, { id: "hc-2", status: "done", suggestions: 9 })).toBe(base);
  });
});

describe("labels", () => {
  it("names the human outcomes and verdicts", () => {
    expect(humanOutcome("meeting_booked")).toEqual({ tone: "success", label: "Meeting booked" });
    expect(humanOutcome("not_interested").tone).toBe("danger");
    expect(humanOutcome(null).label).toBe("—");
    expect(humanOutcome("weird").label).toBe("weird");
    expect(verdict("human_better").label).toBe("Human did better");
    expect(verdict("bot_better").tone).toBe("success");
  });
  it("counts verdicts", () => {
    expect(verdictCounts([{ verdict: "human_better" }, { verdict: "similar" }, { verdict: "human_better" }])).toEqual({ human_better: 2, bot_better: 0, similar: 1 });
  });
  it("recognises a human call id", () => {
    expect(isHumanCallId("hc-abc")).toBe(true);
    expect(isHumanCallId("c-abc")).toBe(false);
  });
});

describe("shaping data for existing components", () => {
  it("builds a History row: file name without its extension, start and end times, a Human marker", () => {
    const r = historyRow(item());
    expect(r).toMatchObject({ id: "hc-1", name: "Rakesh_call_12nov", human: true, suggestions: 3, humanOutcome: "meeting_booked", status: "done" });
    expect(r.ended_at! - r.started_at).toBe(192);
    expect(historyRow(item({ duration_s: null })).ended_at).toBeNull();
  });
  it("handles ISO strings and numbers as times", () => {
    expect(toEpochSeconds("2026-11-26T10:00:00Z")).toBe(Date.parse("2026-11-26T10:00:00Z") / 1000);
    expect(toEpochSeconds(1764140000)).toBe(1764140000);
    expect(toEpochSeconds("garbage")).toBe(0);
    expect(stripExt("a.b.mp3")).toBe("a.b");
  });
  const turns = [
    { speaker: "agent" as const, text: "Namaste, solar ke baare mein baat karni thi", start_s: 0 },
    { speaker: "customer" as const, text: "bahut mehenga hota hai", start_s: 4.2 },
    { speaker: "agent" as const, text: "Samajh sakta hoon", start_s: 7.9 },
  ];
  it("maps agent to the left side and customer to the right, keeping the start time", () => {
    const t = mapTurns(turns);
    expect(t.map((x) => x.speaker)).toEqual(["bot", "customer", "bot"]);
    expect(t[1]).toMatchObject({ index: 1, at: 4.2, text: "bahut mehenga hota hai" });
    expect(offsetsOf(turns)).toEqual([0, 4.2, 7.9]);
  });
  it("builds the context for a suggestion: the line, the one before and the one after", () => {
    const rec = { id: "hc-1", filename: "x.mp3", turns, created_at: "2026-11-26T10:00:00Z" } as HcRecord;
    const c = contextFromHuman(rec, 1)!;
    expect(c).toMatchObject({ call_id: "hc-1", turn_index: 1, lead_name: "x", before: { speaker: "bot", text: turns[0].text }, line: { speaker: "customer", text: turns[1].text }, after: { speaker: "bot" } });
    expect(contextFromHuman(rec, 0)!.before).toBeNull();
    expect(contextFromHuman(rec, 2)!.after).toBeNull();
    expect(contextFromHuman(rec, 9)).toBeNull();
    expect(contextFromHuman({ ...rec, turns: null }, 0)).toBeNull();
  });
});
