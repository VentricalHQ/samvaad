import { describe, expect, it } from "vitest";
import { check, fmt, fmtTarget, goalsFrom, valueOf, type Metrics, type Targets } from "./scorecard";

const T: Targets = { bot_words_per_turn: [11, 14], first_audio_ms: [600, 1000], ack_rate: 0.35, ji_rate: 0.09, questions_per_min: 1.07 };
const none: Metrics = { bot_words_per_turn: null, first_audio_ms: null, ack_rate: null, ji_rate: null, repeated_asks: null, identical_replies: null, barge_ins: null, questions_per_min: null, samvad_share: null, customer_repeat_complaint: null };

describe("check", () => {
  it("a missing value is neither within nor outside", () => expect(check("ack_rate", null, T)).toBeNull());
  it("words per turn must be inside the range", () => {
    expect(check("bot_words_per_turn", 11, T)).toBe("within");
    expect(check("bot_words_per_turn", 14, T)).toBe("within");
    expect(check("bot_words_per_turn", 10.9, T)).toBe("outside");
    expect(check("bot_words_per_turn", 18, T)).toBe("outside");
  });
  it("first audio is within when no slower than the top of the range, even if faster than the bottom", () => {
    expect(check("first_audio_ms", 400, T)).toBe("within");
    expect(check("first_audio_ms", 1000, T)).toBe("within");
    expect(check("first_audio_ms", 1001, T)).toBe("outside");
  });
  it("a point target allows 20% either way", () => {
    expect(check("ack_rate", 0.3, T)).toBe("within");
    expect(check("ack_rate", 0.2, T)).toBe("outside");
    expect(check("ji_rate", 0.05, T)).toBe("outside");
    expect(check("questions_per_min", 1.2, T)).toBe("within");
  });
});

describe("formatting", () => {
  it("formats each metric its own way, with a dash for no data", () => {
    expect(fmt("ack_rate", 0.347)).toBe("35%");
    expect(fmt("first_audio_ms", 812.4)).toBe("812 ms");
    expect(fmt("bot_words_per_turn", 12.34)).toBe("12.3");
    expect(fmt("ji_rate", null)).toBe("–");
  });
  it("formats ranges and single targets", () => {
    expect(fmtTarget("bot_words_per_turn", T)).toBe("11–14");
    expect(fmtTarget("first_audio_ms", T)).toBe("600–1000 ms");
    expect(fmtTarget("ji_rate", T)).toBe("9%");
  });
  it("reads first audio as its median", () => {
    expect(valueOf({ ...none, first_audio_ms: { n: 5, p50: 700, p95: 1200 } }, "first_audio_ms")).toBe(700);
    expect(valueOf(none, "first_audio_ms")).toBeNull();
  });
});

describe("goalsFrom", () => {
  const row = (o: object) => ({ calls: 10, agent_turns: 100, bot_words_per_turn: 15, ack_rate: 0.18, ji_rate: 0.044, questions_per_min: 3.2, ...o });
  const bench = { generated_at: "", Hot: row({}), Cold: row({}), Moderate: row({ calls: 5 }), Unclassified: row({ calls: 1 }) };
  it("uses the blueprint when there is no benchmark", () => expect(goalsFrom(T, null)).toEqual({ targets: T, human: false, calls: 0 }));
  it("uses the hot human figures, keeps the first-audio range and sums every class's calls", () => {
    const g = goalsFrom(T, bench);
    expect(g.human).toBe(true);
    expect(g.calls).toBe(26);
    expect(g.targets.first_audio_ms).toEqual([600, 1000]);
    expect(g.targets.bot_words_per_turn).toBe(15);
    expect(check("bot_words_per_turn", 17.5, g.targets)).toBe("within");
    expect(check("bot_words_per_turn", 11, g.targets)).toBe("outside");
  });
  it("falls back to the blueprint for a figure the benchmark lacks", () => expect(goalsFrom(T, { ...bench, Hot: row({ ji_rate: null }) }).targets.ji_rate).toBe(0.09));
});
