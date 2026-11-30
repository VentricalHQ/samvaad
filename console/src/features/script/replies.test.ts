import { describe, expect, it } from "vitest";
import type { ObjEntry } from "@/lib/objections";
import { replyUse } from "./replies";

const e = (id: string, o: Partial<ObjEntry>): ObjEntry => ({ id, type: "price", flows: ["all"], kind: "rebuttal", text: id, status: "approved", created_by: "x", updated_at: "2026-11-27T00:00:00Z", source: "seed", ...o });
const items = [
  e("seed-price", {}), // untagged seed
  e("v2-price", { script: 2 as unknown as number }), // tagged 2 (the server may send it as a string)
  e("seed-trust", { type: "trust" }), // untagged seed, nothing tagged for it
  e("mine", { source: "console", type: "trust" }), // written in the console
  e("v3-price", { script: "3" as unknown as number }),
];

describe("which replies a script major uses", () => {
  it("script 1: seeds are fallbacks, the console row applies, replies for other scripts do not", () => {
    const u = replyUse(items, 1);
    expect(items.filter((x) => u(x).applies).map((x) => x.id)).toEqual(["seed-price", "seed-trust", "mine"]);
    expect(u(items[0])).toEqual({ applies: true, label: "fallback (untagged)", muted: false });
    expect(u(items[1])).toEqual({ applies: false, label: "script 2 only", muted: true });
    expect(u(items[3]).label).toBe("every version");
  });
  it("script 2: its tagged reply overrides the untagged seed of the same type and kind", () => {
    const u = replyUse(items, 2);
    expect(items.filter((x) => u(x).applies).map((x) => x.id)).toEqual(["v2-price", "seed-trust", "mine"]);
    expect(u(items[0])).toEqual({ applies: false, label: "fallback (untagged), overridden", muted: true });
    expect(u(items[1]).label).toBe("script 2");
    expect(u(items[2]).applies).toBe(true); // a different type: nothing overrides it
  });
  it("a tag of another kind does not override", () => {
    const u = replyUse([e("seed", {}), e("v2-reassure", { script: 2 as unknown as number, kind: "reassure" })], 2);
    expect(u(e("seed", {})).applies).toBe(true);
  });
  it("with no version known, everything applies", () => {
    const u = replyUse(items, null);
    expect(items.every((x) => u(x).applies)).toBe(true);
  });
});
