import { describe, expect, it } from "vitest";
import { createMockHumanCalls } from "./humanCallsMock";

const file = (name: string, seconds: number) => new File([new Uint8Array(seconds * 16000)], name);
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

describe("mock human calls", () => {
  it("lists a finished and a failed call, newest first", async () => {
    const api = createMockHumanCalls({ delayMs: 0 });
    const items = await api.list();
    expect(items.map((i) => i.status)).toEqual(["done", "failed"]);
    expect(items[0]).toMatchObject({ outcome: "callback", suggestions: 2 });
    expect(items[1].error).toMatch(/could not be transcribed/);
  });

  it("estimates the duration and cost without storing anything", async () => {
    const api = createMockHumanCalls({ delayMs: 0 });
    const before = (await api.list()).length;
    const est = await api.estimate(file("call.mp3", 192));
    expect(est.duration_s).toBe(192);
    expect(est.estimate_inr).toBeGreaterThan(1);
    expect((await api.list()).length).toBe(before);
  });

  it("refuses a wrong format and a recording over 20 minutes, with a reason", async () => {
    const api = createMockHumanCalls({ delayMs: 0 });
    await expect(api.estimate(file("notes.txt", 30))).rejects.toMatchObject({ status: 422, message: expect.stringContaining("mp3, wav or m4a") });
    await expect(api.estimate(file("long.mp3", 25 * 60))).rejects.toMatchObject({ status: 422, message: expect.stringContaining("limit is 20") });
  });

  it("an upload is queued, then walks through transcribing and analysing to done with its lessons", async () => {
    const api = createMockHumanCalls({ delayMs: 0, stepMs: 15 });
    const rec = await api.upload(file("new.wav", 90));
    expect(rec.status).toBe("queued");
    const seen = new Set<string>();
    for (let i = 0; i < 40; i++) { seen.add((await api.get(rec.id)).status); await sleep(5); }
    expect([...seen]).toEqual(expect.arrayContaining(["queued", "transcribing", "analysing", "done"]));
    const done = await api.get(rec.id);
    expect(done.analysis?.bot_comparison.length).toBeGreaterThan(0);
    expect((await api.list())[0]).toMatchObject({ id: rec.id, status: "done", suggestions: 2 });
  });

  it("deletes a call, and an unknown id is a 404", async () => {
    const api = createMockHumanCalls({ delayMs: 0 });
    await api.remove("hc-demo2");
    expect((await api.list()).map((i) => i.id)).toEqual(["hc-demo1"]);
    await expect(api.get("hc-demo2")).rejects.toMatchObject({ status: 404 });
    await expect(api.remove("hc-nope")).rejects.toMatchObject({ status: 404 });
  });

  it("every turn index in the analysis points at a real turn", async () => {
    const r = await createMockHumanCalls({ delayMs: 0 }).get("hc-demo1");
    const n = r.turns!.length;
    const idx = [...r.analysis!.objections.map((o) => o.turn_index), ...r.analysis!.questions.map((q) => q.turn_index), ...r.analysis!.bot_comparison.map((c) => c.turn_index), ...r.suggestions!.map((s) => s.turn_index)];
    expect(idx.every((i) => i >= 0 && i < n)).toBe(true);
  });
});
