import { describe, expect, it } from "vitest";
import type { ObjEntry } from "@/lib/objections";
import { botThought, effectText, findingOf, headlineParts, lessonKind, REJECT_TEXT, reviewerSuggests } from "./lesson";

const e = (over: Partial<ObjEntry>): ObjEntry => ({
  id: "1", type: "think_later", flows: ["all"], kind: "example", text: "baad mein baat karte hain", status: "suggested", created_by: "ai", updated_at: "2026-11-26T10:00:00Z", ...over,
});
const text = (parts: { text: string }[]) => parts.map((p) => p.text).join("");

describe("findingOf and lessonKind: use the server's finding, else derive it from type and kind", () => {
  it("uses the finding the reviewer made", () => expect(findingOf(e({ finding: "mislabeled" }))).toBe("mislabeled"));
  it("derives it when missing", () => {
    expect(findingOf(e({}))).toBe("missed");
    expect(findingOf(e({ kind: "negative" }))).toBe("false_alarm");
    expect(findingOf(e({ type: "questions" }))).toBe("unanswered_question");
    expect(findingOf(e({ type: "net_metering" }))).toBe("unanswered_question");
    expect(findingOf(e({ kind: "rebuttal" }))).toBeNull();
  });
  it("answers are their own kind", () => {
    expect(lessonKind(e({ kind: "rebuttal" }))).toBe("answer");
    expect(lessonKind(e({ kind: "reassure" }))).toBe("answer");
    expect(lessonKind(e({ finding: "false_alarm" }))).toBe("false_alarm");
    expect(lessonKind(e({ finding: "missed" }))).toBe("example");
  });
});

describe("headlineParts", () => {
  it("a missed or mislabeled remark", () =>
    expect(text(headlineParts(e({})))).toBe("Proposed lesson: treat remarks like baad mein baat karte hain as Think it over (later)"));
  it("a false alarm is NOT the type, and a look-alike", () =>
    expect(text(headlineParts(e({ kind: "negative", type: "maintenance", text: "kitna time lagega" })))).toBe("Proposed lesson: treat remarks like kitna time lagega as NOT Maintenance (a look-alike)"));
  it("a question names its topic", () =>
    expect(text(headlineParts(e({ type: "net_metering", text: "net metering kya hai" })))).toBe("Proposed lesson: treat remarks like net metering kya hai as a customer question about Net metering"));
  it("a question in the inbox topic has no topic yet", () =>
    expect(text(headlineParts(e({ type: "questions" })))).toContain("about a topic not covered yet"));
  it("an answer is shown as a proposed answer, not a lesson", () => {
    const p = headlineParts(e({ kind: "rebuttal", type: "price", text: "Visit par expert batayenge" }));
    expect(text(p)).toBe("Proposed answer for Price: Visit par expert batayenge");
    expect(p.find((x) => x.bold)?.text).toBe("Price");
  });
  it("bolds the lesson label and quotes the customer's words", () => {
    const p = headlineParts(e({}));
    expect(p.filter((x) => x.bold).map((x) => x.text)).toEqual(["Proposed lesson:", "Think it over (later)"]);
    expect(p.find((x) => x.quote)?.text).toBe("baad mein baat karte hain");
  });
  it("a different chosen type changes the headline (the Edit preview)", () =>
    expect(text(headlineParts(e({}), "ask_family"))).toContain("as Ask family"));
});

describe("botThought and reviewerSuggests", () => {
  it("names what the bot took it for, or nothing", () => {
    expect(botThought({ detected: "price" })).toBe("Price");
    expect(botThought({ detected: "objection:ask_family" })).toBe("Ask family");
    expect(botThought({ detected: "warranty_general" })).toBe("Warranty general");
    expect(botThought({ detected: "answer" })).toBe("an ordinary answer");
    expect(botThought({ detected: "other" })).toBe("something else");
    expect(botThought({ detected: "nothing" })).toBe("nothing");
    expect(botThought({ detected: null })).toBe("nothing");
    expect(botThought({ detected: "" })).toBe("nothing");
  });
  it("shows no 'bot thought' when the server did not send the field", () => expect(botThought({})).toBeNull());
  it("says what the reviewer suggests, by kind", () => {
    expect(reviewerSuggests(e({}))).toBe("Think it over (later)");
    expect(reviewerSuggests(e({ kind: "negative" }))).toBe("not an objection (a look-alike)");
    expect(reviewerSuggests(e({ type: "net_metering" }))).toBe("a question about Net metering");
    expect(reviewerSuggests(e({ type: "questions" }))).toBe("a customer question");
    expect(reviewerSuggests(e({ kind: "rebuttal" }))).toBeNull();
  });
});

describe("effectText and the reject line", () => {
  it("prefers the server's sentence", () => expect(effectText(e({ effect: "Teaches X." }))).toBe("Teaches X."));
  it("but not after the operator changes the type, when it would describe the old one", () =>
    expect(effectText(e({ effect: "Teaches X." }), "ask_family")).toContain("“Ask family” customer example"));
  it("writes its own sentence when the server sent none, and says it does not change what the bot says", () => {
    expect(effectText(e({}))).toBe("Approve adds this as a “Think it over (later)” customer example. Similar remarks will be recognised as that. It does not change what the bot says.");
    expect(effectText(e({ kind: "negative", type: "maintenance" }))).toContain("look-alike that is not “Maintenance”");
    expect(effectText(e({ type: "net_metering" }))).toContain("question about “Net metering”");
    expect(effectText(e({ type: "questions" }))).toContain("Use Edit to pick the topic");
  });
  it("is honest that approving an answer lets the bot say it", () => {
    const t = effectText(e({ kind: "rebuttal", type: "price" }));
    expect(t).toContain("lets the bot say this");
    expect(t).not.toContain("does not change what the bot says");
  });
  it("has the reject line", () => expect(REJECT_TEXT).toBe("Don't learn this; it won't be suggested again."));
});
