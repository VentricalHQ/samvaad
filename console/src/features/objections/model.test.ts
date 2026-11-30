import { describe, expect, it } from "vitest";
import type { ObjEntry } from "@/lib/objections";
import { averageRecall, entriesFor, flowChips, formatInr, groupTypes, setTypeLabels, highlightSegments, inboxItems, pctOrDash, perTypeByRecall, sourceLabel, summarize, tabsFor, toggleFlow, typeLabel, variantRows } from "./model";

const e = (over: Partial<ObjEntry>): ObjEntry => ({
  id: "1", type: "price", flows: ["all"], kind: "example", text: "t", status: "approved", created_by: "x", updated_at: "2026-11-26T10:00:00Z", ...over,
});

describe("summarize", () => {
  it("counts per type in server order, including empty types", () => {
    const rows = summarize([e({ id: "1" }), e({ id: "2", status: "suggested" }), e({ id: "3", type: "trust" })], ["price", "monsoon", "trust"]);
    expect(rows).toEqual([
      { type: "price", total: 2, approved: 1, suggested: 1 },
      { type: "monsoon", total: 0, approved: 0, suggested: 0 },
      { type: "trust", total: 1, approved: 1, suggested: 0 },
    ]);
  });
});

describe("entriesFor", () => {
  it("shows suggestions first, then newest first, and only this type and kind", () => {
    const items = [
      e({ id: "old", updated_at: "2026-11-20T00:00:00Z" }),
      e({ id: "new", updated_at: "2026-11-25T00:00:00Z" }),
      e({ id: "sug", status: "suggested", updated_at: "2026-11-01T00:00:00Z" }),
      e({ id: "other-kind", kind: "rebuttal" }),
      e({ id: "other-type", type: "trust" }),
    ];
    expect(entriesFor(items, "price", "example").map((i) => i.id)).toEqual(["sug", "new", "old"]);
  });
});

describe("flows", () => {
  it("labels all flows and specific flows", () => {
    expect(flowChips(["all"])).toEqual(["All flows"]);
    expect(flowChips([])).toEqual(["All flows"]);
    expect(flowChips(["lead_qualification", "meeting_confirmation"])).toEqual(["Lead qualification", "Meeting confirmation"]);
  });
  it("toggleFlow: all is exclusive and an empty choice means all", () => {
    expect(toggleFlow(["all"], "lead_qualification")).toEqual(["lead_qualification"]);
    expect(toggleFlow(["lead_qualification"], "meeting_confirmation")).toEqual(["lead_qualification", "meeting_confirmation"]);
    expect(toggleFlow(["lead_qualification"], "lead_qualification")).toEqual(["all"]);
    expect(toggleFlow(["lead_qualification", "x"], "all")).toEqual(["all"]);
  });
});

describe("labels and numbers", () => {
  it("names the Q&A topics readably, and the inbox topic for unanswered questions", () => {
    expect(typeLabel("net_metering")).toBe("Net metering");
    expect(typeLabel("price_total")).toBe("Price total");
    expect(typeLabel("questions")).toBe("Unanswered questions");
  });
  it("names the nine objection types readably", () => {
    expect(typeLabel("price")).toBe("Price");
    expect(typeLabel("roof_safety")).toBe("Roof safety");
    expect(typeLabel("think_later")).toBe("Think it over (later)");
    expect(typeLabel("not_interested")).toBe("Not interested");
  });
  it("formats rupees with paise under ₹1", () => {
    expect(formatInr(0.4)).toBe("₹0.40");
    expect(formatInr(12.5)).toBe("₹12.5");
  });
  it("puts types with no measurable recall (null: no cases) last, not first", () => {
    const r = { per_type: [{ type: "none", recall: null }, { type: "weak", recall: 0.4 }, { type: "ok", recall: 0.9 }] } as never;
    expect(perTypeByRecall(r).map((x) => x.type)).toEqual(["weak", "ok", "none"]);
  });
  it("pctOrDash shows a dash for null", () => {
    expect(pctOrDash(null)).toBe("n/a");
    expect(pctOrDash(0.857)).toBe("86%");
  });
  it("averageRecall ignores types without a measurable recall", () => {
    const r = { per_type: [{ recall: 1 }, { recall: 0.5 }, { recall: null }] } as never;
    expect(averageRecall(r)).toBe(0.75);
    expect(averageRecall({ per_type: [{ recall: null }] } as never)).toBeNull();
  });
  it("sorts test results by weakest recall first", () => {
    const r = { per_type: [{ type: "b", recall: 0.9 }, { type: "a", recall: 0.5 }, { type: "c", recall: 0.5 }] } as never;
    expect(perTypeByRecall(r).map((x) => x.type)).toEqual(["a", "c", "b"]);
  });
});

describe("source labels", () => {
  it("names each source and falls back to created_by for older servers", () => {
    expect(sourceLabel({ source: "real_call", created_by: "ai" })).toBe("From call");
    expect(sourceLabel({ source: "seed", created_by: "x" })).toBe("Seed");
    expect(sourceLabel({ source: "human_call", created_by: "ai" })).toBe("From human call");
    expect(sourceLabel({ created_by: "ai" })).toBe("AI suggested");
    expect(sourceLabel({ created_by: "console" })).toBe("Added by you");
    expect(sourceLabel({ created_by: "ashwin" })).toBe("Seed");
    expect(sourceLabel({ created_by: "console", status: "suggested" })).toBe("From a review"); // a proposed answer typed in Review
    expect(sourceLabel({ created_by: "console", status: "approved" })).toBe("Added by you");
  });
});

describe("inboxItems", () => {
  it("ranks suggestions from human calls with the ones from bot calls, ahead of other AI suggestions", () => {
    const items = [e({ id: "ai", status: "suggested", source: "ai", updated_at: "2026-11-26T12:00:00Z" }), e({ id: "human", status: "suggested", source: "human_call", updated_at: "2026-11-25T00:00:00Z" })];
    expect(inboxItems(items).map((i) => i.id)).toEqual(["human", "ai"]);
  });
  it("includes answers typed on a review, but not other console entries", () => {
    const items = [e({ id: "mine", status: "suggested", source: "console", kind: "rebuttal", updated_at: "2026-11-27T00:00:00Z" }), e({ id: "ex", status: "suggested", source: "console", kind: "example" }), e({ id: "ai", status: "suggested", source: "ai" })];
    expect(inboxItems(items).map((i) => i.id)).toEqual(["mine", "ai"]);
  });
  it("lists only suggestions, real-call ones first, then newest first", () => {
    const items = [
      e({ id: "ai-new", status: "suggested", source: "ai", updated_at: "2026-11-26T12:00:00Z" }),
      e({ id: "call-old", status: "suggested", source: "real_call", updated_at: "2026-11-20T00:00:00Z" }),
      e({ id: "approved", status: "approved" }),
      e({ id: "call-new", status: "suggested", source: "real_call", updated_at: "2026-11-25T00:00:00Z" }),
      e({ id: "ai-old", status: "suggested", source: "ai", updated_at: "2026-11-01T00:00:00Z" }),
    ];
    expect(inboxItems(items).map((i) => i.id)).toEqual(["call-new", "call-old", "ai-new", "ai-old"]);
  });
});

describe("groupTypes and tabsFor", () => {
  it("puts the intent types in their own group, apart from the Q&A topics", () => {
    const g = groupTypes(["price", "hurry", "dnc", "net_metering"]);
    expect(g).toEqual({ objections: ["price"], intents: ["hurry", "dnc"], questions: ["net_metering"] });
  });
  it("uses the server's grouping and labels when it sends them, and puts anything unplaced under Questions", () => {
    const g = groupTypes(["price", "brand_new", "net_metering"], { objections: ["price"], intents: ["brand_new_intent"], questions: ["net_metering"] });
    expect(g).toEqual({ objections: ["price"], intents: [], questions: ["net_metering", "brand_new"] });
    setTypeLabels({ hurry: "Customer is in a rush" });
    expect(typeLabel("hurry")).toBe("Customer is in a rush");
    setTypeLabels();
    expect(typeLabel("hurry")).toBe("In a hurry");
    expect(typeLabel("dnc")).toBe("Do not call");
  });
  it("keeps the nine objections in one group and any other type (the Q&A bank) in Questions", () => {
    const g = groupTypes(["price", "monsoon", "net_metering", "trust", "questions"]);
    expect(g.objections).toEqual(["price", "monsoon", "trust"]);
    expect(g.questions).toEqual(["net_metering", "questions"]);
  });
  it("an objection has four tabs, the Q&A bank two", () => {
    expect(tabsFor("price").map((t) => t.kind)).toEqual(["example", "negative", "rebuttal", "reassure"]);
    expect(tabsFor("net_metering").map((t) => t.title)).toEqual(["Customer questions", "Answer"]);
  });
});

describe("variantRows", () => {
  const stats = [
    { id: "a", shown: 40, recovered: 30, booked: 12 },
    { id: "b", shown: 25, recovered: 10, booked: 3 },
    { id: "c", shown: 6, recovered: 0, booked: 0 },
  ];
  it("computes percentages and greys out variants under 10 uses", () => {
    const r = variantRows(stats, ["a", "b", "c", "never"]);
    expect(r.a).toMatchObject({ enough: true, recovered: 0.75, booked: 0.3 });
    expect(r.c.enough).toBe(false);
    expect(r.never).toMatchObject({ shown: 0, enough: false, recovered: null });
  });
  it("flags the weakest variant that has enough data, never a greyed-out one", () => {
    const r = variantRows(stats, ["a", "b", "c"]);
    expect(r.b.weakest).toBe(true);
    expect(r.a.weakest).toBe(false);
    expect(r.c.weakest).toBe(false);
  });
  it("does not flag anyone when fewer than two variants can be compared", () => {
    expect(variantRows(stats, ["a", "c"]).a.weakest).toBe(false);
    expect(Object.values(variantRows([], ["a", "b"])).some((x) => x.weakest)).toBe(false);
  });
  it("breaks a recovered tie on the lower booked rate", () => {
    const r = variantRows([{ id: "x", shown: 20, recovered: 10, booked: 8 }, { id: "y", shown: 20, recovered: 10, booked: 2 }], ["x", "y"]);
    expect(r.y.weakest).toBe(true);
  });
});

describe("highlightSegments", () => {
  const join = (segs: { text: string }[]) => segs.map((s) => s.text).join("");
  it("highlights typed words case-insensitively and keeps all the text", () => {
    const segs = highlightSegments("Bahut MEHENGA lag raha hai", "mehenga lag");
    expect(join(segs)).toBe("Bahut MEHENGA lag raha hai");
    expect(segs.filter((s) => s.hit).map((s) => s.text)).toEqual(["MEHENGA", "lag"]);
  });
  it("uses the server's ranges when given", () => {
    const segs = highlightSegments("abcdefgh", "zzz", [[2, 5]]);
    expect(segs).toEqual([{ text: "ab", hit: false }, { text: "cde", hit: true }, { text: "fgh", hit: false }]);
  });
  it("copes with an empty query, short words and no match", () => {
    expect(highlightSegments("hello", "")).toEqual([{ text: "hello", hit: false }]);
    expect(highlightSegments("hello", "h")).toEqual([{ text: "hello", hit: false }]);
    expect(highlightSegments("hello", "xyz")).toEqual([{ text: "hello", hit: false }]);
  });
  it("highlights Devanagari text too", () => {
    expect(highlightSegments("बहुत महंगा है", "महंगा").filter((s) => s.hit).map((s) => s.text)).toEqual(["महंगा"]);
  });
});
