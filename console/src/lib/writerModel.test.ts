import { describe, expect, it } from "vitest";
import { writerView } from "./writerModel";

describe("writerView", () => {
  it("is empty for a missing or odd record", () => {
    for (const r of [undefined, null, "x", []]) expect(writerView(r)).toMatchObject({ baseModel: null, eval60: null, latency: null, trainRows: null });
  });
  it("reads the writer's fields and the eval60 pass counts", () => {
    const v = writerView({ base_model: "qwen", adapter: { name: "w4", hosted: true }, data: { train_rows: 900, valid_rows: 100 }, evaluation: { eval60: { n: 60, pass_all: 51, pass_harsh: 20, of_harsh: 25, pass_other: 28, of_other: 35, sarvam_harsh: 15, sarvam_other: 30 }, eval100: null }, latency: { full_p50_ms: 800, streamed_p95_ms: 1100 }, lifecycle: { note: "candidate" } });
    expect(v).toMatchObject({ baseModel: "qwen", adapter: "w4", hosted: true, trainRows: 900, validRows: 100, note: "candidate" });
    expect(v.eval60).toEqual({ n: 60, passAll: 51, harsh: "20 of 25", other: "28 of 35", sarvamHarsh: "15 of 25", sarvamOther: "30 of 35" });
    expect(v.latency).toMatchObject({ fullP50: 800, fullP95: null, streamedP95: 1100 });
  });
});

import { sunoView } from "./writerModel";
describe("sunoView", () => {
  it("is empty for a missing record", () => expect(sunoView(undefined)).toMatchObject({ baseModel: null, audio: null, versusSarvam: null }));
  it("reads the listener's record, with an object field as a short line", () => {
    const v = sunoView({ base_model: "whisper", tuning: "lora", runtime: { engine: "vllm", gpu: "L4" }, audio: { encoding: "pcm16", rate: 16000, language: "hi", endpointing: { ms: 500 } }, evaluation: { vs_sarvam: null }, lifecycle: { status: "experimental" } });
    expect(v).toMatchObject({ baseModel: "whisper", tuning: "lora", runtime: "engine vllm, gpu L4", audio: "pcm16 · 16000 Hz · hi", endpointing: "ms 500", status: "experimental", versusSarvam: null });
  });
});
