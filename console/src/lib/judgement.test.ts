import { describe, expect, it } from "vitest";
import type { Turn } from "@/lib/types";
import { judgements, reviewOf, samvadShare, shareText } from "./judgement";

const base = { at: 0, sentiment: null, interrupted: false, latency_ms: null };
const bot = (index: number, line_id: string): Turn => ({ ...base, index, speaker: "bot", text: line_id, line_id });
const cust = (index: number, chooser: Turn["chooser"], intent = "answer", shadow?: string): Turn => ({ ...base, index, speaker: "customer", text: "x", line_id: null, intent, chooser, shadow: shadow ? { label: shadow } : null });
const ch = (pick: string, top: string, agree: boolean, guess = false) => ({ controller_pick: pick, ranked: [{ id: top, score: 0.12 }, { id: pick, score: 0.05 }], agree, guess });

describe("judgements", () => {
  it("puts the judgement on the bot line that is the controller's pick, past an acknowledgement", () => {
    const t = [bot(0, "ask_bill"), cust(1, ch("ask_meter", "ask_roof_combo", false)), bot(2, "ack_bill"), bot(3, "ask_meter")];
    const j = judgements(t);
    expect([...j.keys()]).toEqual([3]);
    expect(j.get(3)?.chooser.agree).toBe(false);
  });
  it("falls back to the first bot line after the customer", () => {
    const t = [cust(0, ch("a", "a", true)), bot(1, "other")];
    expect([...judgements(t).keys()]).toEqual([1]);
  });
  it("skips customer turns with no chooser", () => {
    expect(judgements([cust(0, null), bot(1, "x")]).size).toBe(0);
  });
});

describe("reviewOf", () => {
  it("counts agreement, lists disagreements and compares intent readings", () => {
    const t = [cust(0, ch("intro", "intro", true), "answer", "answer"), bot(1, "intro"), cust(2, ch("ask_meter", "ask_roof_combo", false), "answer", "repeat"), bot(3, "ask_meter"), cust(4, ch("x", "x", true, true))];
    const r = reviewOf(t);
    expect(r).toMatchObject({ judged: 3, agreed: 2, guessing: 1, pct: 66.7 });
    expect(r.disagreements).toEqual([{ customerIndex: 2, botIndex: 3, bot: "ask_meter", preferred: "ask_roof_combo", score: 0.12, guess: false }]);
    expect(r.intent).toMatchObject({ n: 2, agree: 1, pct: 50 });
    expect(r.intent.differ).toEqual([{ index: 2, parser: "answer", samvad: "repeat" }]);
  });
  it("is empty for a call without judgements", () => {
    expect(reviewOf([bot(0, "x")])).toMatchObject({ judged: 0, pct: null });
  });
});

describe("samvadShare", () => {
  const cust = (chooser?: object) => ({ speaker: "customer", chooser } as unknown as Turn);
  it("counts the replies Samvaad decided out of the ones with a real choice", () => {
    const s = samvadShare([cust({ applied: true }), cust({ applied: false, blocked_by: "samvad_below_threshold" }), cust({ applied: false, blocked_by: "no_alternative" }), cust({ applied: true })]);
    expect(s).toEqual({ choices: 3, applied: 2, share: 2 / 3 });
    expect(shareText(s)).toBe("2 of 3");
  });
  it("ignores turns with no reading, bot turns and readings from an older server", () => {
    expect(samvadShare([cust(), { speaker: "bot" } as unknown as Turn, cust({ agree: true })])).toEqual({ choices: 0, applied: 0, share: null });
  });
});
