import { describe, expect, it } from "vitest";
import type { ObjEntry } from "@/lib/objections";
import { flagsOf, kindOf, matches, sourceKind } from "./rows";

const e = (o: Partial<ObjEntry>): ObjEntry => ({ id: "1", type: "price", flows: ["all"], kind: "example", text: "t", status: "suggested", created_by: "ai", updated_at: "2026-11-26T10:00:00Z", ...o });

describe("review rows", () => {
  it("tells lessons from proposed answers", () => {
    expect(kindOf({ kind: "example" })).toBe("lesson");
    expect(kindOf({ kind: "negative" })).toBe("lesson");
    expect(kindOf({ kind: "rebuttal" })).toBe("answer");
    expect(kindOf({ kind: "reassure" })).toBe("answer");
  });
  it("groups the source as bot call, human call or other", () => {
    expect(sourceKind({ source: "real_call", created_by: "ai" })).toBe("bot");
    expect(sourceKind({ source: "human_call", created_by: "human_call" })).toBe("human");
    expect(sourceKind({ source: "console", created_by: "console" })).toBe("other");
  });
  it("parses warning chips out of the reason and leaves the rest", () => {
    const r = flagsOf("A customer said this. Not converted: the model did not answer. Check gender. Check: may have dropped “free visit”");
    expect(r.flags.map((f) => f.label)).toEqual(["Not converted", "Check gender", "Check: may have dropped"]);
    expect(r.flags[0].detail).toBe("the model did not answer");
    expect(r.flags[2].detail).toBe("“free visit”");
    expect(r.plain).toBe("A customer said this");
    expect(flagsOf(null)).toEqual({ flags: [], plain: null });
    expect(flagsOf("Just a reason").flags).toEqual([]);
  });
  it("filters by kind and source", () => {
    const a = e({ kind: "rebuttal", source: "human_call" });
    expect(matches(a, { kind: "answer", source: "human" })).toBe(true);
    expect(matches(a, { kind: "lesson", source: "all" })).toBe(false);
    expect(matches(a, { kind: "all", source: "bot" })).toBe(false);
  });
});
