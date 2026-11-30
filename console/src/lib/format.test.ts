import { describe, expect, it } from "vitest";
import { formatCallback, modeLabel, voiceLabel } from "./format";

describe("voiceLabel", () => {
  it("shows the first segment of a speaker id, capitalised", () => {
    expect(voiceLabel("ritu_hi_customer_warm")).toBe("Voice: Ritu");
    expect(voiceLabel("KAVYA_hi")).toBe("Voice: Kavya");
  });
  it("says cloned for a cloned voice", () => {
    expect(voiceLabel("cloned")).toBe("Voice: cloned");
  });
  it("copes with an empty id", () => {
    expect(voiceLabel("")).toBe("Voice");
  });
});

describe("formatCallback", () => {
  it("joins the customer's words with the resolved time", () => {
    const out = formatCallback("कल शाम पाँच बजे", "2026-11-27T17:00:00");
    expect(out).toMatch(/^कल शाम पाँच बजे \(Fri 27 Nov, 17:00\)$/);
  });
  it("uses whichever part exists", () => {
    expect(formatCallback("kal shaam", null)).toBe("kal shaam");
    expect(formatCallback(null, "2026-11-27T17:00:00")).toBe("Fri 27 Nov, 17:00");
    expect(formatCallback(null, null)).toBeNull();
    expect(formatCallback("  ", undefined)).toBeNull();
  });
  it("keeps an unparseable timestamp as written", () => {
    expect(formatCallback(null, "tomorrow evening")).toBe("tomorrow evening");
  });
});

describe("modeLabel", () => {
  it("names the two modes", () => {
    expect(modeLabel("natural")).toBe("Natural AI");
    expect(modeLabel("script")).toBe("Script");
    expect(modeLabel(undefined)).toBe("Script");
  });
});
