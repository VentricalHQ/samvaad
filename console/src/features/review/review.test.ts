import { describe, expect, it, vi } from "vitest";
import type { EntryPatch, NewEntry, ObjEntry } from "@/lib/objections";
import { asNot, asType, defaultMeaning, describePlan, meaningGroups, planSave, RIGHT, takesAnswer } from "./meaning";
import { canUndo, CANNOT_RECLASSIFY, CANNOT_RETYPE, reviewedFromLists, saveLesson, UNDO_WINDOW_MS } from "./save";

const entry = (over: Partial<ObjEntry> = {}): ObjEntry => ({
  id: "e1", type: "price", flows: ["all"], kind: "example", text: "bahut mehenga hai", status: "suggested", created_by: "ai", updated_at: "2026-11-26T10:00:00Z", ...over,
});
const groups = { objections: ["price", "trust"], intents: ["hurry", "dnc"], questions: ["net_metering"] };

describe("meaning options", () => {
  it("pre-selects the reviewer's own answer: its type, or 'not' for a look-alike", () => {
    expect(defaultMeaning(entry())).toBe("type:price");
    expect(defaultMeaning(entry({ kind: "negative" }))).toBe("not:price");
  });
  it("offers Objections, Intents, Questions, a look-alike option and 'The bot was right'", () => {
    const g = meaningGroups(entry(), groups);
    expect(g.map((x) => x.label)).toEqual(["Objections", "Intents", "Questions", "Just a look-alike", "No change"]);
    expect(g[3].options[0]).toEqual({ value: "not:price", label: "Not Price, only sounds like it" });
    expect(g[4].options[0]).toEqual({ value: RIGHT, label: "The bot was right" });
  });
  it("always offers the entry's own type, even the inbox topic the server does not list", () => {
    const q = meaningGroups(entry({ type: "questions" }), groups).find((x) => x.label === "Questions")!;
    expect(q.options.map((o) => o.value)).toContain("type:questions");
  });
  it("names the inbox topic plainly instead of the bare word Questions", () => {
    const q = meaningGroups(entry({ type: "questions" }), groups).find((x) => x.label === "Questions")!;
    expect(q.options.find((o) => o.value === "type:questions")!.label).toBe("Question, topic not chosen yet");
    expect(q.options.find((o) => o.value === "type:net_metering")!.label).toBe("Net metering");
  });
  it("leaves out a group that has nothing in it", () => {
    expect(meaningGroups(entry(), { objections: ["price"], intents: [], questions: [] }).map((x) => x.label)).toEqual(["Objections", "Just a look-alike", "No change"]);
  });
  it("the answer box applies only to a real meaning", () => {
    expect(takesAnswer(asType("price"))).toBe(true);
    expect(takesAnswer(asNot("price"))).toBe(false);
    expect(takesAnswer(RIGHT)).toBe(false);
  });
});

describe("planSave", () => {
  it("'The bot was right' rejects", () => expect(planSave(entry(), RIGHT, "ignored")).toEqual({ action: "reject" }));
  it("keeping the reviewer's type with no answer is a plain approve", () => expect(planSave(entry(), asType("price"), "")).toEqual({ action: "approve" }));
  it("a different type changes the type", () => expect(planSave(entry(), asType("hurry"), "")).toEqual({ action: "approve", type: "hurry" }));
  it("a typed answer goes with the chosen type, trimmed", () =>
    expect(planSave(entry(), asType("hurry"), "  Theek hai, main jaldi karti hoon  ")).toEqual({ action: "approve", type: "hurry", answer: { type: "hurry", text: "Theek hai, main jaldi karti hoon" } }));
  it("an answer with the reviewer's own type needs no type change", () =>
    expect(planSave(entry(), asType("price"), "Visit par batayenge")).toEqual({ action: "approve", answer: { type: "price", text: "Visit par batayenge" } }));
  it("a look-alike that turns out to be real changes kind to example", () =>
    expect(planSave(entry({ kind: "negative" }), asType("trust"), "")).toEqual({ action: "approve", type: "trust", kind: "example" }));
  it("an example that is only a look-alike changes kind to negative, and takes no answer", () =>
    expect(planSave(entry(), asNot("price"), "typed anyway")).toEqual({ action: "approve", kind: "negative" }));
  it("a look-alike kept as a look-alike is a plain approve", () => expect(planSave(entry({ kind: "negative" }), asNot("price"), "")).toEqual({ action: "approve" }));
  it("describes what will happen, and says when an answer will wait for approval", () => {
    expect(describePlan(entry(), RIGHT, "")).toContain("Rejects this lesson");
    expect(describePlan(entry(), asType("hurry"), "")).toContain("“In a hurry” customer example");
    expect(describePlan(entry(), asType("price"), "x")).toContain("proposed answer for a final approval");
    expect(describePlan(entry(), asNot("price"), "")).toContain("not “Price”");
  });
});

function fakeApi(over: { create?: (b: NewEntry) => Promise<ObjEntry>; update?: (id: string, p: EntryPatch) => Promise<ObjEntry> } = {}) {
  const create = vi.fn(over.create ?? (async (b: NewEntry) => entry({ id: "ans1", type: b.type, kind: b.kind, text: b.text, status: b.status ?? "approved" })));
  const update = vi.fn(over.update ?? (async (_id: string, p: EntryPatch) => entry({ ...(p.type ? { type: p.type } : {}), ...(p.kind ? { kind: p.kind } : {}), ...(p.status ? { status: p.status } : {}) })));
  return { create, update, api: { create, update } };
}

describe("saveLesson", () => {
  it("rejects with a single call", async () => {
    const f = fakeApi();
    await saveLesson(f.api, entry(), { action: "reject" });
    expect(f.update).toHaveBeenCalledTimes(1);
    expect(f.update).toHaveBeenCalledWith("e1", { status: "rejected" });
    expect(f.create).not.toHaveBeenCalled();
  });

  it("creates the proposed answer first, as suggested, then retypes, then approves, in that order", async () => {
    const f = fakeApi();
    const decided = vi.fn();
    await saveLesson(f.api, entry(), { action: "approve", type: "hurry", answer: { type: "hurry", text: "Theek hai" } }, { decided });
    expect(f.create).toHaveBeenCalledWith({ type: "hurry", kind: "rebuttal", text: "Theek hai", status: "suggested" });
    expect(f.update.mock.calls.map((c) => c[1])).toEqual([{ type: "hurry" }, { status: "approved" }]);
    expect(f.create.mock.invocationCallOrder[0]).toBeLessThan(f.update.mock.invocationCallOrder[0]);
    expect(decided).toHaveBeenCalledOnce();
  });

  it("treats a merge into an existing entry as a success: no approve call, the row is decided as rejected", async () => {
    const f = fakeApi({ update: async () => entry({ status: "rejected", merged_into: "known1", reason: "Already known as Trust" }) });
    const merged = vi.fn(), decided = vi.fn();
    await saveLesson(f.api, entry(), { action: "approve", type: "trust", answer: { type: "trust", text: "Theek hai" } }, { merged, decided });
    expect(f.create).toHaveBeenCalledOnce(); // the proposed answer was created first and stays
    expect(f.update).toHaveBeenCalledTimes(1); // no approve after the merge
    expect(merged).toHaveBeenCalledOnce();
    expect(decided.mock.calls[0][0]).toMatchObject({ status: "rejected", merged_into: "known1" });
  });

  it("changes type and kind together in one patch", async () => {
    const f = fakeApi();
    await saveLesson(f.api, entry({ kind: "negative" }), { action: "approve", type: "trust", kind: "example" });
    expect(f.update.mock.calls[0][1]).toEqual({ type: "trust", kind: "example" });
  });

  it("stops everything when the proposed answer fails the claims check (nothing else changed)", async () => {
    const f = fakeApi({ create: async () => { throw new Error("Mentions a number"); } });
    await expect(saveLesson(f.api, entry(), { action: "approve", type: "hurry", answer: { type: "hurry", text: "50000 mein" } })).rejects.toThrow("Mentions a number");
    expect(f.update).not.toHaveBeenCalled();
  });

  it("pulls an answer back to suggested at once if the server created it as approved", async () => {
    const f = fakeApi({ create: async (b) => entry({ id: "ans1", type: b.type, kind: "rebuttal", text: b.text, status: "approved" }) });
    const onAnswer = vi.fn();
    await saveLesson(f.api, entry(), { action: "approve", answer: { type: "price", text: "ok" } }, { onAnswer });
    expect(f.update.mock.calls[0]).toEqual(["ans1", { status: "suggested" }]);
    expect(onAnswer).toHaveBeenCalledWith(expect.objectContaining({ status: "suggested" }));
  });

  it("does not create the answer twice on a retry", async () => {
    const f = fakeApi();
    await saveLesson(f.api, entry(), { action: "approve", answer: { type: "price", text: "ok" } }, { answerAlreadySaved: true });
    expect(f.create).not.toHaveBeenCalled();
  });

  it("refuses to approve when the server ignored the type change", async () => {
    const f = fakeApi({ update: async () => entry() }); // type unchanged
    await expect(saveLesson(f.api, entry(), { action: "approve", type: "hurry" })).rejects.toThrow(CANNOT_RETYPE);
    expect(f.update).toHaveBeenCalledTimes(1); // the approval was never sent
  });

  it("refuses to approve when the server ignored the kind change", async () => {
    const f = fakeApi({ update: async () => entry() }); // kind unchanged
    await expect(saveLesson(f.api, entry(), { action: "approve", kind: "negative" })).rejects.toThrow(CANNOT_RECLASSIFY);
    expect(f.update).toHaveBeenCalledTimes(1);
  });

  it("a plain approve is one call", async () => {
    const f = fakeApi();
    await saveLesson(f.api, entry(), { action: "approve" });
    expect(f.update.mock.calls).toEqual([["e1", { status: "approved" }]]);
  });
});

describe("the Reviewed list", () => {
  const NOW = Date.parse("2026-11-26T12:00:00Z");
  it("allows undo for 24 hours", () => {
    expect(canUndo("2026-11-26T11:00:00Z", NOW)).toBe(true);
    expect(canUndo(new Date(NOW - UNDO_WINDOW_MS).toISOString(), NOW)).toBe(true);
    expect(canUndo(new Date(NOW - UNDO_WINDOW_MS - 1000).toISOString(), NOW)).toBe(false);
    expect(canUndo("not a date", NOW)).toBe(false);
    expect(canUndo("2026-11-26T13:00:00Z", NOW)).toBe(false); // from the future
  });
  it("builds a fallback list from rejected and learned-approved entries, newest first", () => {
    const rej = [entry({ id: "r", status: "rejected", updated_at: "2026-11-25T00:00:00Z" })];
    const app = [entry({ id: "a1", status: "approved", source: "real_call", updated_at: "2026-11-26T00:00:00Z" }), entry({ id: "seed", status: "approved", source: "seed", created_by: "ashwin" })];
    const items = reviewedFromLists(rej, app);
    expect(items.map((i) => [i.id, i.decision])).toEqual([["a1", "approved"], ["r", "rejected"]]);
    expect(items[0].reviewed_by).toBeNull();
  });
});
