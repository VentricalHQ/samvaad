import { describe, expect, it } from "vitest";
import { familyName, modelLabel } from "./family";

describe("family names", () => {
  it("names the two Samvaad models and falls back sensibly", () => {
    expect(familyName("intent")).toBe("Samvaad Samjho");
    expect(familyName("reply-chooser")).toBe("Samvaad Chuno");
    expect(familyName(undefined)).toBe("Samvaad Samjho"); // an older server has only the intent model
    expect(familyName("slot-filler")).toBe("Samvaad Slot Filler");
    expect(familyName("intent", "Samvaad Samjho (beta)")).toBe("Samvaad Samjho (beta)"); // the server's own name wins
  });
  it("puts the version after the name", () => {
    expect(modelLabel("reply-chooser", "1.0.0")).toBe("Samvaad Chuno 1.0.0");
  });
});
