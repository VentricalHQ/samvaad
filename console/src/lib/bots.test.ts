import { describe, expect, it } from "vitest";
import { sampleEstimate, blankContent, changesOf, copy, rangeOf, rupees, slug, voiceName } from "./bots";

describe("bots", () => {
  it("formats rupees", () => { expect(rupees(0.456)).toBe("₹0.46"); expect(rupees(3.5)).toBe("₹3.50"); expect(rupees(42)).toBe("₹42"); expect(rupees(null)).toBe("—"); });
  it("names a voice", () => { expect(voiceName({ tts_speaker: "anushka", voice_id: null })).toBe("anushka"); expect(voiceName({ tts_speaker: "a", voice_id: "c1" })).toBe("Cloned (c1)"); expect(voiceName(null)).toBe("—"); expect(voiceName("kavya")).toBe("kavya"); });
  it("sends only the parts that changed", () => {
    const a = blankContent(); const b = copy(a);
    expect(changesOf(a, b)).toEqual({});
    b.voice.pace = 1.1; b.tone.warmth = "warm";
    expect(Object.keys(changesOf(a, b)).sort()).toEqual(["tone", "voice"]);
    b.name = "X";
    expect(Object.keys(changesOf(a, b)).sort()).toEqual(["name", "tone", "voice"]);
  });
  it("reads a range either way, with a fallback", () => { expect(rangeOf({ min: 1, max: 2 }, [0, 9])).toEqual([1, 2]); expect(rangeOf([3, 4], [0, 9])).toEqual([3, 4]); expect(rangeOf(undefined, [0, 9])).toEqual([0, 9]); });
  it("estimates a sample from the price per 1000 characters", () => { expect(sampleEstimate(500, 30)).toBe(15); expect(sampleEstimate(500, undefined)).toBeNull(); });
  it("makes an id from a name", () => { expect(slug("Asha  Rao!")).toBe("asha-rao"); });
});
