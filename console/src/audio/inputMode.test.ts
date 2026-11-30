import { describe, expect, it } from "vitest";
import { audioConstraintsFor, defaultInputMode } from "./inputMode";

describe("inputMode", () => {
  it("defaults to phone line only for a BlackHole device", () => {
    expect(defaultInputMode("BlackHole 2ch (Virtual)")).toBe("phone");
    expect(defaultInputMode("blackhole 16ch")).toBe("phone");
    expect(defaultInputMode("MacBook Pro Microphone")).toBe("laptop");
    expect(defaultInputMode(undefined)).toBe("laptop");
    expect(defaultInputMode("")).toBe("laptop");
  });

  it("phone line sends raw audio: no echo cancellation, noise suppression or AGC", () => {
    expect(audioConstraintsFor("phone")).toEqual({ echoCancellation: false, noiseSuppression: false, autoGainControl: false });
  });

  it("laptop mic turns echo cancellation and noise suppression on, AGC stays off", () => {
    expect(audioConstraintsFor("laptop")).toEqual({ echoCancellation: true, noiseSuppression: true, autoGainControl: false });
  });
});
