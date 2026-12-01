import { describe, expect, it } from "vitest";
import { modeLabel } from "./format";

describe("modeLabel", () => {
  it("names the three ways a call can run", () => {
    expect(modeLabel("script")).toBe("Script");
    expect(modeLabel("natural")).toBe("Natural AI");
    expect(modeLabel("agent")).toBe("Instruction-led");
    expect(modeLabel(null)).toBe("Script");
  });
});
