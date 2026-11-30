import { describe, expect, it } from "vitest";
import { conversionOf } from "./Converted";

describe("conversionOf", () => {
  it("shows the original only when it differs from the converted text", () => {
    expect(conversionOf({ text: "जी", original_text: "ji" }).original).toBe("ji");
    expect(conversionOf({ text: "जी", original_text: "जी" }).original).toBeNull();
    expect(conversionOf({ text: "जी", original_text: null }).original).toBeNull();
    expect(conversionOf({ text: "जी" }).original).toBeNull();
  });
  it("warns only when the reason starts with Not converted", () => {
    expect(conversionOf({ text: "x", reason: "Not converted: model down" }).warning).toBe("Not converted: model down");
    expect(conversionOf({ text: "x", reason: "A customer said this" }).warning).toBeNull();
  });
});
