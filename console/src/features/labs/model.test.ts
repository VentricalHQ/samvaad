import { describe, expect, it } from "vitest";
import type { ListenResult, StageId, UnderstandResult } from "@/lib/labs";
import { allAgree, applyLive, confidenceNote, costFromMessage, emptyLive, fmtMs, liveText, paidPicked, pct, rulesAgreement, PIPELINE_STAGES, stageTone, stagesFor, timeShares } from "./model";

const r = (engine: string, text: string, ok = true): ListenResult => ({ engine, label: engine, paid: false, ok, text });

describe("labs model", () => {
  it("formats times", () => {
    expect(fmtMs(null)).toBe("n/a");
    expect(fmtMs(undefined)).toBe("n/a");
    expect(fmtMs(320.4)).toBe("320 ms");
    expect(fmtMs(1234)).toBe("1.2 s");
  });
  it("sees agreement through case, spacing and punctuation, and needs two engines", () => {
    expect(allAgree([r("a", "हाँ, लगा है।"), r("b", "हाँ लगा है")])).toBe(true);
    expect(allAgree([r("a", "हाँ लगा है"), r("b", "हां लगा है")])).toBe(false);
    expect(allAgree([r("a", "x")])).toBe(false);
    expect(allAgree([r("a", "x"), r("b", "", false), r("c", "x")])).toBe(true);
  });
  it("lists the paid engines that were picked", () => {
    const engines = [{ id: "suno", label: "Suno", available: true, paid: false }, { id: "sarvam", label: "Sarvam", available: true, paid: true }];
    expect(paidPicked(engines, ["suno"])).toEqual([]);
    expect(paidPicked(engines, ["suno", "sarvam"]).map((e) => e.id)).toEqual(["sarvam"]);
  });
  it("reads the rupee figure out of the server's message", () => {
    expect(costFromMessage("this run costs about Rs 0.06 (Sarvam): send allow_paid to confirm")).toBe("0.06");
    expect(costFromMessage("no figure here")).toBeNull();
  });
  it("describes confidence", () => {
    expect(confidenceNote({ mean: 0.87, min: 0.4 })).toBe("confidence 87% (weakest word 40%)");
    expect(confidenceNote(undefined)).toBeNull();
  });
});

describe("live transcript", () => {
  it("keeps finished sentences and shows the one still being heard", () => {
    let s = applyLive(emptyLive, { event: "speech_start" });
    expect(s.speaking).toBe(true);
    s = applyLive(s, { event: "partial", text: "मेरा" });
    s = applyLive(s, { event: "partial", text: "मेरा बिल" });
    expect(liveText(s)).toBe("मेरा बिल");
    s = applyLive(s, { event: "final", text: "मेरा बिल तीन हज़ार" });
    expect(s.partial).toBe("");
    s = applyLive(s, { event: "speech_end" });
    s = applyLive(s, { event: "partial", text: "ठीक" });
    expect(liveText(s)).toBe("मेरा बिल तीन हज़ार ठीक");
    expect(s.speaking).toBe(false);
  });
  it("ignores an empty final, records errors and ends on done", () => {
    let s = applyLive(emptyLive, { event: "final", text: "  " });
    expect(s.finals).toEqual([]);
    s = applyLive(s, { event: "error", message: "suno connection dropped" });
    expect(s.error).toBe("suno connection dropped");
    expect(applyLive(s, { event: "done" }).done).toBe(true);
  });
  it("formats a probability as a percentage", () => {
    expect(pct(0.941)).toBe("94%");
    expect(pct(1)).toBe("100%");
  });
});

describe("rulesAgreement", () => {
  const u = (intent: string | null, g: string | null, st: string | null): UnderstandResult => ({ label: "x", confidence: 0.9, ms: 1, version: "2.3.0", top: [], intent, detected: null, acts: true, min_conf: 0.6, allowed_here: true, rules: { global: g, stage: st ? { intent: st, fields: {} } : null } });
  it("agrees when a rule reached the same intent", () => {
    expect(rulesAgreement(u("dnc", "dnc", null))).toBe("agree");
    expect(rulesAgreement(u("objection", null, "objection"))).toBe("agree");
  });
  it("differs when the rules read it another way", () => {
    expect(rulesAgreement(u("price", "dnc", null))).toBe("differ");
  });
  it("is silent when the rules had nothing specific to say", () => {
    expect(rulesAgreement(u("answer", null, "answer"))).toBe("silent");
    expect(rulesAgreement(u("price", null, null))).toBe("silent");
  });
});

describe("pipeline stages", () => {
  it("lists every stage once, in call order, ending at Speak", () => {
    expect(PIPELINE_STAGES.map((s) => s.id)).toEqual(["input", "listen", "understand", "decide", "choose", "write", "speak"]);
    expect(PIPELINE_STAGES.every((s) => s.role && s.takes && s.gives && s.component)).toBe(true);
  });
  it("colours a stage by what happened to it", () => {
    expect(stageTone("ran")).toBe("success");
    expect(stageTone("fallback")).toBe("warning");
    expect(stageTone("error")).toBe("danger");
    expect(stageTone("skipped")).toBe("neutral");
  });
  it("shares the total time between the stages that were timed", () => {
    const st = (id: StageId, ms: number | null) => ({ id, status: "ran" as const, ms, summary: "", detail: {} });
    expect(timeShares([st("listen", 300), st("understand", 100), st("decide", null), st("write", 600)])).toEqual([{ id: "listen", ms: 300, pct: 30 }, { id: "understand", ms: 100, pct: 10 }, { id: "write", ms: 600, pct: 60 }]);
    expect(timeShares([st("listen", null)])).toEqual([]);
  });
});

describe("stagesFor", () => {
  it("keeps the same seven stages in both modes and renames the three that change", () => {
    expect(stagesFor("script")).toBe(PIPELINE_STAGES);
    const a = stagesFor("agent");
    expect(a.map((x) => x.id)).toEqual(PIPELINE_STAGES.map((x) => x.id));
    expect(a.find((x) => x.id === "decide")?.title).toBe("Policy");
    expect(a.find((x) => x.id === "write")?.title).toBe("Converse");
    expect(a.find((x) => x.id === "choose")?.role).toMatch(/no script/);
    expect(a.find((x) => x.id === "listen")).toEqual(PIPELINE_STAGES.find((x) => x.id === "listen"));
  });
});
