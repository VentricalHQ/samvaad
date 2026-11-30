import { describe, expect, it } from "vitest";
import type { GoldCandidate } from "@/lib/gold";
import { groupLabels, inFilter, labelName, nextTodo, quickPicks } from "./model";

const c = (id: string, label: string | null = null): GoldCandidate => ({ id, text: id, prev: null, prev_customer: null, llm_label: null, label });
const ALL = ["answer", "other", "question", "price", "think_later", "hurry", "repeat", "not_interested", "ask_family", "monsoon", "zzz_new"];

describe("gold labels", () => {
  it("groups the labels and puts an unknown one under Other", () => {
    const g = groupLabels(ALL);
    expect(g.map((x) => x.id)).toEqual(["answer", "objections", "questions", "intents", "other"]);
    expect(g.find((x) => x.id === "other")?.labels).toEqual(["other", "zzz_new"]);
    expect(groupLabels(["price"]).map((x) => x.id)).toEqual(["objections"]);
    expect(labelName("think_later")).toBe("Think later");
  });
  it("offers the AI's guess first, then what is used most, at most nine, only known labels", () => {
    expect(quickPicks("monsoon", ALL)[0]).toBe("monsoon");
    expect(quickPicks("price", ALL, { question: 9, other: 3 }).slice(0, 3)).toEqual(["price", "question", "other"]);
    expect(quickPicks(null, ALL)).toHaveLength(9);
    expect(quickPicks("not_a_label", ["answer", "other"])).toEqual(["answer", "other"]);
  });
  it("filters and finds the next one to do, wrapping round and skipping skipped ones", () => {
    const list = [c("a", "price"), c("b"), c("d"), c("e")];
    const skipped = new Set(["d"]);
    expect(list.filter((x) => inFilter(x, "todo", skipped)).map((x) => x.id)).toEqual(["b", "e"]);
    expect(list.filter((x) => inFilter(x, "done", skipped)).map((x) => x.id)).toEqual(["a"]);
    expect(list.filter((x) => inFilter(x, "skipped", skipped)).map((x) => x.id)).toEqual(["d"]);
    expect(nextTodo(list, "b", skipped)?.id).toBe("e");
    expect(nextTodo(list, "e", skipped)?.id).toBe("b");
    expect(nextTodo([c("a", "x")], "a", new Set())).toBeNull();
  });
});
