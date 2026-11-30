import { describe, expect, it } from "vitest";
import { normaliseCall, normaliseDetail, normalisePipeline, normaliseSummary } from "@/lib/dataset";
import { etaText, labelName, lengthText, pctOf, topWithOther } from "./model";

describe("dataset helpers", () => {
  it("writes an ETA and a length in plain words", () => {
    expect([etaText(null), etaText(20), etaText(600), etaText(3900)]).toEqual(["–", "under a minute", "10 min", "1 h 05 min"]);
    expect([lengthText(null), lengthText(125)]).toEqual(["–", "2:05"]);
    expect([pctOf(1, 4), pctOf(1, 0), pctOf(4, 4412), pctOf(0, 10)]).toEqual(["25%", "–", "<1%", "0%"]);
  });
  it("shows the biggest categories and folds the tail into Other", () => {
    const data = Object.fromEntries(Array.from({ length: 12 }, (_, i) => [`c${i}`, 100 - i]));
    const rows = topWithOther(data, 8);
    expect(rows).toHaveLength(9);
    expect(rows[8]).toEqual({ label: "Other (4)", n: 92 + 91 + 90 + 89, other: true });
    expect(topWithOther({ a: 3, b: 0, c: 1 }, 8).map((r) => r.label)).toEqual(["a", "c"]);
  });
});

describe("normalisers survive missing and odd fields", () => {
  it("reads a summary whose percentage may be 0-1 or 0-100", () => {
    expect(normaliseSummary({ calls: 10, turns: 40, labelled_pct: 62 }).labelled_pct).toBeCloseTo(0.62);
    expect(normaliseSummary({ labelled_pct: 0.5 }).labelled_pct).toBe(0.5);
    expect(normaliseSummary(null)).toMatchObject({ calls: 0, labelled_pct: null, by_kind: {}, labels: { customer_intent: {}, agent_act: {} } });
  });
  it("reads calls and a run with parts missing", () => {
    expect(normaliseCall({ id: "a", quality: "good", labelled: true })).toMatchObject({ id: "a", quality: "good", labelled: true, turns: null, kind: null });
    expect(normaliseCall({ id: "a", quality: "weird" }).quality).toBeNull();
    expect(normalisePipeline({ active: true, total: 5, stages: { queued: 2 } })).toMatchObject({ active: true, total: 5, done: 0, failed: 0, eta_s: null, stages: { queued: 2 } });
    expect(normalisePipeline(undefined).active).toBe(false);
  });
});

describe("Track D's real shapes", () => {
  it("reads the pipeline's count of active calls, and an ETA in minutes or seconds", () => {
    const p = normalisePipeline({ total: 100, done: 40, failed: 2, active: 3, stages: { queued: 55, downloading: 1, transcribing: 1, labelling: 1, done: 40, failed: 2 }, rate_per_min: 0.25, eta_minutes: 12, eta_s: 720, current_run: "r1" });
    expect(p).toMatchObject({ active: true, total: 100, done: 40, failed: 2, rate_per_min: 0.25, eta_s: 720 });
    expect(normalisePipeline({ total: 5, done: 5, active: 0, eta_minutes: 0, eta_s: 0 })).toMatchObject({ active: false, eta_s: 0 });
    expect(normalisePipeline({ active: 1, eta_minutes: 2 }).eta_s).toBe(120);
  });
  it("reads a summary with labelled counts, unrated quality and kind:label keys", () => {
    const s = normaliseSummary({ calls: 4403, training_calls: 1731, turns: 1412319, by_quality: { good: 1, unrated: 2 }, labelled: { customer: { labelled: 30, total: 100 }, agent: { labelled: 20, total: 100 } }, labelled_pct: 0.25, by_label_kind: { objection: 5 }, labels: { customer_intent: { "objection:price": 3 }, agent_act: { greet: 1 } } });
    expect(s).toMatchObject({ training_calls: 1731, labelled_turns: 50, labelled_total: 200, labelled_pct: 0.25, by_quality: { good: 1, unrated: 2 }, by_label_kind: { objection: 5 } });
    expect(labelName("objection:price")).toBe("Price (objection)");
    expect(labelName("echo_ack")).toBe("Echo ack");
  });
  it("reads a list row and a call whose turns carry any number of labels", () => {
    expect(normaliseCall({ call_id: "c1", source: "prod_ozonetel", call_kind: "tele_fresh", language: "hi", quality: null, agent_tier: "top", duration_s: 295, turns: 33, labelled_turns: 30 })).toMatchObject({ id: "c1", kind: "tele_fresh", quality: null, labelled: true, labelled_turns: 30, agent_tier: "top" });
    expect(normaliseCall({ call_id: "c2", turns: 4, labelled_turns: 0 }).labelled).toBe(false);
    const d = normaliseDetail({ call: { call_id: "c1", call_kind: "tele_fresh", quality: "good" }, turns: [
      { idx: 0, role: "agent", text: "Namaste [name]", labels: [{ kind: "agent_act", label: "greet", source: "llm", worked: null }] },
      { idx: 1, role: "customer", text: "haan", labels: [{ kind: "answer", label: "bill", source: "llm", worked: true }, { kind: "intent", label: "repeat", source: "llm", worked: false }] },
      { idx: 2, role: "other", text: "…", labels: [] },
    ] });
    expect(d).toMatchObject({ id: "c1", kind: "tele_fresh", quality: "good", turns: 3, labelled: true });
    expect(d.turn_list.map((t) => [t.speaker, t.labels.length])).toEqual([["agent", 1], ["customer", 2], ["other", 0]]);
    expect(d.turn_list[1].labels[0]).toEqual({ kind: "answer", label: "bill", source: "llm", worked: true });
  });
});

describe("batch status (Track D's shape)", () => {
  it("derives the current batch and the total from the list", () => {
    const p = normalisePipeline({ total: 300, done: 130, failed: 1, active: 5, current_run: "run-1", transcribed: 190, labelling_pending: 60, batches: [
      { batch: 1, total: 60, queued: 0, transcribing: 0, transcribed: 60, labelled: 60, failed: 0, status: "done", eta_minutes: 0 },
      { batch: 2, total: 60, queued: 0, transcribing: 0, transcribed: 60, labelled: 10, failed: 1, status: "labelling", eta_minutes: 0 },
      { batch: 3, total: 60, queued: 40, transcribing: 4, transcribed: 16, labelled: 0, failed: 0, status: "transcribing", eta_minutes: 25 },
    ] });
    expect(p).toMatchObject({ run: "run-1", batch: 2, batch_total: 3, transcribed: 190, labelling_pending: 60 });
    expect(p.batches[2]).toMatchObject({ batch: "3", transcribed: 16, labelled: 0, status: "transcribing", eta_s: 1500 });
    expect(p.batches[0].eta_s).toBe(0);
  });
  it("has no current batch when all are done or none are listed, and tolerates an unknown ETA", () => {
    expect(normalisePipeline({ batches: [{ batch: 1, total: 5, status: "done", eta_minutes: 0 }] })).toMatchObject({ batch: null, batch_total: 1 });
    expect(normalisePipeline({ total: 5 })).toMatchObject({ run: null, batch: null, batch_total: null, batches: [], transcribed: null });
    expect(normalisePipeline({ batches: [{ batch: 4, status: "queued", eta_minutes: null }] }).batches[0].eta_s).toBeNull();
  });
});
