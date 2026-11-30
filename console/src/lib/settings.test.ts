import { describe, expect, it } from "vitest";
import { changesOf, valueText, type Settings } from "./settings";

const saved: Settings = {
  writer: { value: "sarvam", options: [{ value: "sarvam", label: "Sarvam", available: true, reason: null }, { value: "likho", label: "Samvaad Likho", available: true, reason: null }] },
  samvad_led: { value: true, type: "bool" },
  filler_delay_s: { value: 1.2, type: "float" },
};

describe("changesOf", () => {
  it("sends only what differs from the saved value", () => {
    expect(changesOf(saved, { writer: "likho", samvad_led: true, filler_delay_s: 1.2 })).toEqual({ writer: "likho" });
    expect(changesOf(saved, { samvad_led: false })).toEqual({ samvad_led: false });
  });
  it("ignores unknown keys, blanks and NaN", () => {
    expect(changesOf(saved, { nope: 1, writer: undefined, filler_delay_s: Number.NaN })).toEqual({});
  });
});

describe("valueText", () => {
  it("uses the option's label, on/off for a switch, a dash for nothing", () => {
    expect(valueText(saved.writer, "likho")).toBe("Samvaad Likho");
    expect(valueText(saved.samvad_led, true)).toBe("on");
    expect(valueText(saved.filler_delay_s, 2)).toBe("2");
    expect(valueText(undefined, null)).toBe("—");
  });
});
