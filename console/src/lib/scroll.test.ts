import { describe, expect, it } from "vitest";
import { isNearBottom } from "./scroll";

describe("isNearBottom", () => {
  it("is true at the bottom and within the slack", () => {
    expect(isNearBottom({ scrollHeight: 1000, scrollTop: 600, clientHeight: 400 })).toBe(true);
    expect(isNearBottom({ scrollHeight: 1000, scrollTop: 570, clientHeight: 400 })).toBe(true);
  });
  it("is false once the operator has scrolled up", () => {
    expect(isNearBottom({ scrollHeight: 1000, scrollTop: 200, clientHeight: 400 })).toBe(false);
  });
  it("is true when nothing scrolls (short content, or the stacked phone layout)", () => {
    expect(isNearBottom({ scrollHeight: 300, scrollTop: 0, clientHeight: 300 })).toBe(true);
  });
});
