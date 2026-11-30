import { describe, expect, it } from "vitest";
import { reasonText, writerLabel, writerTitle, writerTotal, writerUsed, type WriterInfo } from "./writer";

const w = (backend_used: WriterInfo["backend_used"], extra: Partial<WriterInfo> = {}): WriterInfo => ({ backend_used, ...extra });

describe("writer", () => {
  it("names who wrote the reply", () => {
    expect(writerLabel(w("samvad"))).toBe("written by Samvaad");
    expect(writerLabel(w("sarvam"))).toBe("Sarvam backup");
    expect(writerLabel(w("script"))).toBe("script");
  });
  it("puts the reasons in words", () => {
    expect(reasonText("slow")).toBe("too slow");
    expect(reasonText("error:Timeout")).toBe("error (Timeout)");
    expect(reasonText("check:pushy")).toBe("its check failed (pushy)");
    expect(reasonText(null)).toBe("");
  });
  it("the hover has the time and why Samvaad did not write it", () => {
    expect(writerTitle(w("sarvam", { ms: 812.4, attempts: [{ backend: "samvad", reason: "slow" }, { backend: "sarvam", reason: null }], cost_inr: 0.04 }))).toBe("Writer took 812 ms · Samvaad: too slow · ₹0.04");
    expect(writerTitle(w("samvad"))).toBe("written by Samvaad");
  });
  it("counts who said the replies the writer was asked about, skipping scripted turns", () => {
    const u = writerUsed([{ writer: w("samvad") }, { writer: w("samvad") }, { writer: w("sarvam") }, { writer: w("script") }, { writer: null }, {}]);
    expect(u).toEqual({ samvad: 2, sarvam: 1, script: 1 });
    expect(writerTotal(u)).toBe(4);
  });
});

import { attemptsLine, timingsText } from "./writer";
describe("attemptsLine", () => {
  it("shows a race", () => {
    expect(attemptsLine({ backend_used: "sarvam", attempts: [{ backend: "samvad", reason: "lost_race", ms: 612, raced: false }, { backend: "sarvam", reason: null, ms: 540, raced: true }] })).toBe("Likho 612 ms lost the race · Sarvam 540 ms won");
  });
  it("shows a refusal and a skip in words", () => {
    expect(attemptsLine({ backend_used: "sarvam", attempts: [{ backend: "samvad", reason: "check:claims" }, { backend: "sarvam", reason: null }] })).toBe("Likho refused: claims · Sarvam wrote it");
    expect(attemptsLine({ backend_used: "samvad", attempts: [{ backend: "sarvam", reason: "skipped:cheap" }, { backend: "samvad", reason: null }] })).toBe("Sarvam not asked: cheap · Likho wrote it");
  });
  it("says nothing for a single plain attempt or none", () => {
    expect(attemptsLine({ backend_used: "samvad", attempts: [{ backend: "samvad", reason: null, ms: 400 }] })).toBeNull();
    expect(attemptsLine({ backend_used: "samvad" })).toBeNull();
    expect(attemptsLine(null)).toBeNull();
  });
});
describe("timingsText", () => {
  it("shows speech and total, or nothing", () => {
    expect(timingsText({ tts_ms: 310.2, total_ms: 920 })).toBe("speech 310 ms · total 920 ms");
    expect(timingsText({ total_ms: 920 })).toBe("total 920 ms");
    expect(timingsText(undefined)).toBeNull();
  });
});
