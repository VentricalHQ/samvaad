import { describe, expect, it } from "vitest";
import { writerName } from "./candidateReplies";

describe("candidate replies", () => {
  it("names the writers", () => {
    expect(writerName("likho")).toBe("Samvaad Likho");
    expect(writerName("sarvam")).toBe("Sarvam");
  });
});
