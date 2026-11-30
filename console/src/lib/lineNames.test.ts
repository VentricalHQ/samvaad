import { describe, expect, it } from "vitest";
import { lineName } from "./lineNames";

describe("lineName", () => {
  it("maps known and patterned ids", () => {
    expect(lineName("ask_meter")).toBe("Meter question");
    expect(lineName("ask_roof_combo")).toBe("Roof and combo question");
    expect(lineName("ack_bill")).toBe("Acknowledge bill");
    expect(lineName("intro")).toBe("Introduction");
    expect(lineName("something_new")).toBe("Something new");
    expect(lineName(null)).toBe("–");
  });
});
