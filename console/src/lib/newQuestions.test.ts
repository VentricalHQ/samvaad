import { describe, expect, it } from "vitest";
import { validTopic } from "./newQuestions";

describe("validTopic", () => {
  it("accepts snake_case ids of 2 to 40 characters", () => {
    expect(validTopic("panel_brand")).toBe(true);
    expect(validTopic("ab")).toBe(true);
    expect(validTopic("a" + "b".repeat(39))).toBe(true);
  });
  it("refuses anything else", () => {
    for (const t of ["", "a", "Panel_brand", "1panel", "_panel", "panel-brand", "panel brand", "a" + "b".repeat(40)]) expect(validTopic(t)).toBe(false);
  });
});
