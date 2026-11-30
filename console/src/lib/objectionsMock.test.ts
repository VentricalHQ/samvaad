import { beforeEach, describe, expect, it } from "vitest";
import { ApiError } from "./api";
import { createMockApi } from "./objectionsMock";

let api: ReturnType<typeof createMockApi>;
beforeEach(() => { api = createMockApi({ delayMs: 0 }); });

describe("mock objections API", () => {
  it("lists the nine objection types plus the Q&A bank, the flows and the seeded entries", async () => {
    const lib = await api.list();
    expect(lib.types.slice(0, 9)).toEqual(["price", "monsoon", "maintenance", "roof_safety", "think_later", "ask_family", "competitor", "trust", "not_interested"]);
    expect(lib.types).toContain("net_metering"); // a Q&A topic is a type of its own
    expect(lib.types.at(-1)).toBe("questions");
    expect(lib.flows).toContain("lead_qualification");
    expect(lib.items.some((i) => i.status === "suggested")).toBe(true);
  });

  it("creates approved entries and defaults flows to all", async () => {
    const e = await api.create({ type: "trust", kind: "example", text: "  kya yeh sach hai?  " });
    expect(e).toMatchObject({ status: "approved", flows: ["all"], text: "kya yeh sach hai?", created_by: "console" });
  });

  it("converts a typed answer and keeps what was typed; a failed conversion is flagged", async () => {
    const e = await api.create({ type: "trust", kind: "rebuttal", text: "We visit first, no obligation", status: "suggested" });
    expect(e.text).not.toBe("We visit first, no obligation");
    expect(e.original_text).toBe("We visit first, no obligation");
    const edited = await api.update(e.id, { text: "पहले विज़िट होती है" });
    expect(edited.original_text).toBeNull();
    expect((await api.create({ type: "trust", kind: "example", text: "is it real" })).original_text).toBeUndefined();
    const bad = await api.create({ type: "trust", kind: "rebuttal", text: "noconvert please" });
    expect(bad.reason).toMatch(/^Not converted: /);
    expect(bad.text).toBe("noconvert please");
  });

  it("closes a retype onto an existing entry as a duplicate instead of failing", async () => {
    const known = await api.create({ type: "trust", kind: "example", text: "kya yeh sach hai" });
    const s = await api.create({ type: "price", kind: "example", text: "Kya yeh sach hai", status: "suggested" });
    const r = await api.update(s.id, { type: "trust" });
    expect(r).toMatchObject({ status: "rejected", merged_into: known.id });
    expect(r.reason).toMatch(/^Already known as/);
  });

  it("rejects a rebuttal that states a price with 422 and a reason", async () => {
    await expect(api.create({ type: "price", kind: "rebuttal", text: "Sirf ₹50,000 mein lag jayega" })).rejects.toMatchObject({ status: 422 });
    const err = await api.create({ type: "price", kind: "reassure", text: "20% discount milega" }).catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.message).toMatch(/price|discount|subsidy/i);
  });

  it("allows a customer example to mention money (only bot lines are claim-checked)", async () => {
    await expect(api.create({ type: "price", kind: "example", text: "₹50000 bahut zyada hai" })).resolves.toMatchObject({ status: "approved" });
  });

  it("rejects a look-alike that duplicates an example of the same type", async () => {
    await expect(api.create({ type: "price", kind: "negative", text: "Bahut mehenga lag raha hai" })).rejects.toMatchObject({ status: 422 });
  });

  it("approves a suggestion, edits flows, and deletes", async () => {
    const sug = (await api.list()).items.find((i) => i.status === "suggested")!;
    expect((await api.update(sug.id, { status: "approved" })).status).toBe("approved");
    expect((await api.update(sug.id, { flows: ["lead_qualification"] })).flows).toEqual(["lead_qualification"]);
    expect((await api.update(sug.id, { flows: [] })).flows).toEqual(["all"]);
    await api.remove(sug.id);
    await expect(api.update(sug.id, { text: "x" })).rejects.toMatchObject({ status: 404 });
  });

  it("suggest adds Suggested entries and an estimate does not change anything", async () => {
    const before = (await api.list()).items.length;
    expect((await api.estimateSuggest({ type: "price", kind: "example", n: 5 })).estimate_inr).toBeGreaterThan(0);
    expect((await api.list()).items).toHaveLength(before);
    const res = await api.suggest({ type: "price", kind: "example", n: 3 });
    expect(res.items).toHaveLength(3);
    expect(res.items.every((i) => i.status === "suggested" && i.created_by === "ai")).toBe(true);
    expect((await api.list()).items).toHaveLength(before + 3);
  });

  it("remembers the last test run", async () => {
    const fresh = createMockApi({ delayMs: 0, empty: true });
    expect(await fresh.lastEval()).toBeNull();
    const r = await fresh.runEval();
    expect(r.per_type).toHaveLength(9);
    expect(await fresh.lastEval()).toEqual(r);
  });

  it("an empty library lists no entries", async () => {
    expect((await createMockApi({ delayMs: 0, empty: true }).list()).items).toEqual([]);
  });

  it("has suggestions learned from real calls, each with a reason, a call and a turn", async () => {
    const fromCalls = (await api.list()).items.filter((i) => i.source === "real_call");
    expect(fromCalls.length).toBeGreaterThan(0);
    for (const e of fromCalls) expect(e).toMatchObject({ status: "suggested", reason: expect.any(String), call_id: expect.any(String), turn_index: expect.any(Number) });
  });

  it("context: the customer line with the bot line before it, and null for an entry with no call", async () => {
    const items = (await api.list()).items;
    const withCall = items.find((i) => i.source === "real_call")!;
    const ctx = await api.context(withCall.id);
    expect(ctx).toMatchObject({ call_id: withCall.call_id, turn_index: withCall.turn_index, line: { speaker: "customer", text: withCall.text }, before: { speaker: "bot" } });
    expect(await api.context(items.find((i) => i.source !== "real_call")!.id)).toBeNull();
  });

  it("stats are keyed by approved rebuttal and reassure entries, including a barely used one", async () => {
    const items = (await api.list()).items;
    const ids = new Set(items.filter((i) => (i.kind === "rebuttal" || i.kind === "reassure") && i.status === "approved").map((i) => i.id));
    const stats = await api.stats();
    expect(stats.length).toBe(ids.size);
    expect(stats.every((s) => ids.has(s.id) && s.recovered <= s.shown && s.booked <= s.recovered)).toBe(true);
    expect(stats.some((s) => s.shown < 10)).toBe(true);
  });

  it("search ranks the closest wording first, across types, and an empty query finds nothing", async () => {
    const hits = await api.search("bahut mehenga lag raha hai");
    expect(hits[0].entry.text).toBe("bahut mehenga lag raha hai");
    expect(hits[0].score).toBeGreaterThan(hits[hits.length - 1].score - 1e-9);
    expect(new Set(hits.map((h) => h.entry.type)).size).toBeGreaterThan(0);
    expect(await api.search("   ")).toEqual([]);
    expect((await api.search("barish", 2)).length).toBeLessThanOrEqual(2);
  });

  it("analyze: the estimate changes nothing, a run adds suggestions from that call and logs a run", async () => {
    const before = (await api.list()).items.length;
    expect((await api.estimateAnalyze("demo1")).estimate_inr).toBeGreaterThan(0);
    expect((await api.list()).items).toHaveLength(before);
    const res = await api.analyze("demo1");
    expect(res.suggestions.every((s) => s.status === "suggested" && s.source === "real_call" && s.call_id === "demo1")).toBe(true);
    expect((await api.list()).items).toHaveLength(before + res.suggestions.length);
    expect((await api.runs())[0]).toMatchObject({ call_id: "demo1", suggestions: res.suggestions.length, status: "ok" });
  });

  it("reject is a PATCH to rejected: the entry answers once, then is left out of the list", async () => {
    const sug = (await api.list()).items.find((i) => i.status === "suggested")!;
    expect((await api.update(sug.id, { status: "rejected" })).status).toBe("rejected");
    expect((await api.list()).items.some((i) => i.id === sug.id)).toBe(false);
  });

  it("a Q&A topic has phrasings and one answer, and a deferring answer is marked", async () => {
    const mine = (await api.list()).items.filter((i) => i.type === "net_metering");
    expect(mine.filter((i) => i.kind === "example").length).toBeGreaterThan(0);
    expect(mine.filter((i) => i.kind === "rebuttal")).toHaveLength(1);
    expect(mine.find((i) => i.kind === "rebuttal")!.defer).toBe(true);
  });

  it("per-call learning: the objection and question moments with the rebuttal used, plus the review; null for unknown calls", async () => {
    const l = (await api.callLearning("demo1"))!;
    expect(l.instances.map((i) => i.kind)).toEqual(["objection", "question", "objection"]);
    expect(l.instances[0]).toMatchObject({ detected: "price", outcome: "recovered" });
    expect(l.review).toMatchObject({ model: expect.any(String), status: "ok" });
    expect(await api.callLearning("nope")).toBeNull();
  });

  it("list can be limited to what one call produced", async () => {
    const mine = (await api.list({ call_id: "demo1" })).items;
    expect(mine.length).toBeGreaterThan(0);
    expect(mine.every((i) => i.call_id === "demo1")).toBe(true);
    expect((await api.list({ call_id: "no-such-call" })).items).toEqual([]);
  });

  it("suggestions from calls carry the reviewer's finding, what the bot thought, and some an effect sentence", async () => {
    const fromCalls = (await api.list()).items.filter((i) => i.source === "real_call");
    expect(new Set(fromCalls.map((i) => i.finding))).toEqual(new Set(["missed", "false_alarm", "mislabeled", "unanswered_question"]));
    expect(fromCalls.every((i) => i.detected !== undefined)).toBe(true);
    expect(fromCalls.some((i) => i.effect) && fromCalls.some((i) => !i.effect)).toBe(true); // both server and fallback wording get exercised
  });

  it("PATCH can change an entry's type, and refuses an unknown one", async () => {
    const q = (await api.list()).items.find((i) => i.type === "questions")!;
    expect((await api.update(q.id, { type: "net_metering" })).type).toBe("net_metering");
    await expect(api.update(q.id, { type: "nope" })).rejects.toMatchObject({ status: 422 });
  });

  it("groups the types into objections, intents and questions, with the intent types listed", async () => {
    const lib = await api.list();
    expect(lib.groups!.objections).toHaveLength(9);
    expect(lib.groups!.intents).toEqual(expect.arrayContaining(["hurry", "dnc", "wrong_person"]));
    expect(lib.groups!.questions).toEqual(expect.arrayContaining(["net_metering", "questions"]));
    expect(lib.types.slice(0, 9)).toEqual(lib.groups!.objections);
  });

  it("POST honours status suggested (a proposed answer waits for approval)", async () => {
    const a = await api.create({ type: "hurry", kind: "rebuttal", text: "Theek hai, main jaldi karti hoon", status: "suggested" });
    expect(a.status).toBe("suggested");
    expect((await api.create({ type: "hurry", kind: "rebuttal", text: "Doosra jawab" })).status).toBe("approved");
  });

  it("PATCH can change the kind too (a look-alike that is really an objection)", async () => {
    const neg = (await api.list()).items.find((i) => i.kind === "negative" && i.status === "suggested")!;
    const moved = await api.update(neg.id, { type: "trust", kind: "example" });
    expect(moved).toMatchObject({ type: "trust", kind: "example" });
  });

  it("the Reviewed list shows decisions with who and when, newest first, and an undo puts the entry back", async () => {
    const before = await api.reviewed();
    expect(before.map((r) => r.decision)).toEqual(expect.arrayContaining(["approved", "rejected"]));
    expect(before.every((r) => r.reviewed_by && r.reviewed_at)).toBe(true);
    expect(before.map((r) => r.reviewed_at)).toEqual([...before.map((r) => r.reviewed_at)].sort().reverse());
    const sug = (await api.list()).items.find((i) => i.status === "suggested")!;
    await api.update(sug.id, { status: "approved" });
    expect((await api.reviewed())[0]).toMatchObject({ id: sug.id, decision: "approved" });
    await api.update(sug.id, { status: "suggested" }); // undo
    expect((await api.reviewed()).some((r) => r.id === sug.id)).toBe(false);
    expect((await api.list()).items.find((i) => i.id === sug.id)!.status).toBe("suggested");
  });

  it("a rejected entry is hidden from the library but listed as reviewed, and undo brings it back", async () => {
    const rej = (await api.reviewed()).find((r) => r.decision === "rejected")!;
    expect((await api.list()).items.some((i) => i.id === rej.id)).toBe(false);
    await api.update(rej.id, { status: "suggested" });
    expect((await api.list()).items.some((i) => i.id === rej.id)).toBe(true);
  });

  it("has suggestions learned from the uploaded human call, filterable by its id, with no bot-call context", async () => {
    const mine = (await api.list({ call_id: "hc-demo1" })).items;
    expect(mine.length).toBeGreaterThan(0);
    expect(mine.every((i) => i.source === "human_call" && i.status === "suggested" && i.call_id === "hc-demo1")).toBe(true);
    // the bot's call store does not know this call, like the real server: its context comes from the human-call record
    expect(await api.context(mine[0].id)).toBeNull();
  });
});
