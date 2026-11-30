import { describe, expect, it } from "vitest";
import { listenerNotice, sttText } from "./listener";

describe("listenerNotice", () => {
  it("says nothing when the call got who it asked for, or the record has no listener", () => {
    expect(listenerNotice({ requested: "suno", used: "suno" })).toBeNull();
    expect(listenerNotice(null)).toBeNull();
    expect(listenerNotice({ used: "sarvam" })).toBeNull();
  });
  it("explains a fallback", () => {
    expect(listenerNotice({ requested: "suno", used: "sarvam", reason: "suno_unavailable" })).toBe("Samvaad Suno was not available, so Sarvam heard this call instead of Samvaad Suno.");
    expect(listenerNotice({ requested: "suno", used: "sarvam" })).toContain("it was not available");
  });
});

describe("sttText", () => {
  it("shows the listener and the time, or nothing", () => {
    expect(sttText("suno", 310.4)).toBe("Suno · 310 ms");
    expect(sttText("sarvam", null)).toBe("Sarvam");
    expect(sttText(null, null)).toBeNull();
  });
});
