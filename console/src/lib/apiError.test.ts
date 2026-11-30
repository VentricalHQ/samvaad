import { describe, expect, it } from "vitest";
import { detailReason } from "./apiError";

describe("detailReason", () => {
  it("reads a plain string", () => expect(detailReason({ detail: "No call is running" })).toBe("No call is running"));
  it("capitalises the first letter of a lowercase reason (the server's claim check is lowercase)", () => {
    expect(detailReason({ detail: { code: "claim_check", field: "text", reason: "mentions a number" } })).toBe("Mentions a number");
    expect(detailReason({ detail: "no such entry" })).toBe("No such entry");
  });
  it("reads the claim-check object", () => {
    expect(detailReason({ detail: { code: "claim_check", field: "text", reason: "mentions a price (₹)" } })).toBe("Mentions a price (₹)");
  });
  it("falls back to message or msg inside an object", () => {
    expect(detailReason({ detail: { message: "too long" } })).toBe("Too long");
    expect(detailReason({ detail: { msg: "bad" } })).toBe("Bad");
  });
  it("joins FastAPI's default validation list", () => {
    expect(detailReason({ detail: [{ loc: ["body", "text"], msg: "field required" }, { msg: "second" }] })).toBe("Field required; second");
  });
  it("returns null for anything else", () => {
    expect(detailReason(null)).toBeNull();
    expect(detailReason({})).toBeNull();
    expect(detailReason({ detail: [] })).toBeNull();
    expect(detailReason({ detail: 5 })).toBeNull();
  });
});
