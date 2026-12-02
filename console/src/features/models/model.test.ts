import { describe, expect, it } from "vitest";
import { benchLabel, classChanges, dateText, deltaText, deltaTone, languageGroups, matchesSearch, monthGroups, pctText, pipelineStages, sourceItems, sourcesOf, text } from "./model";

describe("number text", () => {
  it("shows fractions as percent and missing values as a dash", () => {
    expect(pctText(0.9123)).toBe("91.2%");
    expect(pctText(null)).toBe("—");
    expect(pctText(undefined)).toBe("—");
  });
  it("writes a change in points with a sign", () => {
    expect(deltaText(0.0123)).toBe("+1.2 pts");
    expect(deltaText(-0.004)).toBe("−0.4 pts");
    expect(deltaText(0)).toBe("0.0 pts");
    expect(deltaText(null)).toBe("—");
    expect([deltaTone(0.02), deltaTone(-0.02), deltaTone(0), deltaTone(null)]).toEqual(["success", "danger", "neutral", "neutral"]);
  });
});

describe("labels and lists", () => {
  it("names benchmarks and dates", () => {
    expect(benchLabel("real_bot_calls")).toBe("Real bot calls");
    expect(benchLabel("new_set")).toBe("New set");
    expect(dateText(null)).toBe("—");
    expect(dateText("not a date")).toBe("not a date");
  });
  it("orders class changes with the biggest drop first", () => {
    expect(classChanges({ a: 0.02, b: -0.05, c: 0 }).map(([k]) => k)).toEqual(["b", "c", "a"]);
    expect(classChanges(undefined)).toEqual([]);
  });
  it("lists data sources from objects or names", () => {
    expect(sourceItems([{ name: "real_calls", rows: 1840 }, "gold"])).toEqual(["real_calls (1,840)", "gold"]);
    expect(sourceItems(undefined)).toEqual([]);
  });
});

describe("tolerant readers (shapes seen on the deployed API)", () => {
  it("reads sources as a list or as the server's note", () => {
    expect(sourcesOf([{ name: "a.jsonl", rows: 5 }, { name: "b" }])).toEqual({ items: [{ name: "a.jsonl", rows: 5 }, { name: "b", rows: null }], note: null });
    expect(sourcesOf("UNKNOWN: exact files and hashes were not recorded")).toEqual({ items: [], note: "UNKNOWN: exact files and hashes were not recorded" });
    expect(sourcesOf(null)).toEqual({ items: [], note: null });
  });
  it("turns any value into short text, never an object", () => {
    expect(text({ other_cap: 1500, label_policy: "v1: drop noise" })).toBe("other cap 1500 · label policy v1: drop noise");
    expect(text(true)).toBe("true");
    expect(text(null)).toBeNull();
    expect(text("")).toBeNull();
    expect(text(["a", "b"])).toBe("a, b");
  });
  it("names language groups with display names and skips empty ones", () => {
    expect(languageGroups({ supported: ["hi", "hi-Latn"], partial: [], unsupported: ["mr", "zz"], names: { hi: "Hindi (Devanagari)", mr: "Marathi" } })).toEqual([
      { label: "Works", tone: "success", items: ["Hindi (Devanagari)", "hi-Latn"] },
      { label: "Not supported", tone: "danger", items: ["Marathi", "zz"] },
    ]);
    expect(languageGroups(null)).toEqual([]);
    expect(languageGroups({ supported: "oops" })).toEqual([]);
  });
});

import { isStable, lifecycleOf } from "./model";
describe("lifecycle", () => {
  it("knows the five stages and nothing else", () => {
    expect(lifecycleOf("stable")).toMatchObject({ tone: "success", muted: false });
    expect(lifecycleOf("candidate")?.tone).toBe("warning");
    expect(lifecycleOf("experimental")?.tone).toBe("neutral");
    expect(lifecycleOf("deprecated")?.muted).toBe(true);
    expect(lifecycleOf("trained")).toBeNull(); // an older server's training status is not a lifecycle
    expect(lifecycleOf(null)).toBeNull();
    expect([isStable("Stable"), isStable("candidate"), isStable(undefined)]).toEqual([true, false, false]);
  });
});

import { languageSummary, plainReason } from "./model";
describe("plain language", () => {
  it("says what an internal reason means and keeps the original", () => {
    expect(plainReason({ bump: "initial", bump_reason: "assigned by hand (history): the first bundle takes the version of the intent model it started from" }, "Samvaad"))
      .toEqual({ text: "First Samvaad release", original: "assigned by hand (history): the first bundle takes the version of the intent model it started from" });
    expect(plainReason({ bump: "minor", bump_reason: "assigned by hand when versions became semantic (history)" }, "Samvaad Intent").text).toBe("Earlier version, numbered afterwards");
    expect(plainReason({ bump: "patch", bump_reason: "same data and contract" }, "Samvaad Intent")).toEqual({ text: "same data and contract", original: null });
    expect(plainReason({}, "Samvaad")).toEqual({ text: "", original: null });
  });
  it("summarises languages in a few words", () => {
    expect(languageSummary({ supported: ["hi", "hi-Latn", "hi-en"], partial: ["en"], names: {} })).toEqual({ main: "Hindi · Hinglish · Hindi-English", sub: "English: partial" });
    expect(languageSummary({ supported: ["hi"], partial: [] })).toEqual({ main: "Hindi", sub: "" });
    expect(languageSummary(null)).toBeNull();
  });
});

import { normaliseAgreement } from "@/lib/modelsApi";
describe("normaliseAgreement", () => {
  it("reads versions and derives a missing percentage", () => {
    const r = normaliseAgreement({ versions: [{ version: "2.1.0", calls: 3, intent: { n: 10, agree: 8 }, chooser: { n: 4, agree: 1, pct: 25, guessing: 2 } }, { version: "" }] });
    expect(r).toEqual([{ version: "2.1.0", calls: 3, intent: { n: 10, agree: 8, pct: 80, guessing: undefined }, chooser: { n: 4, agree: 1, pct: 25, guessing: 2 } }]);
    expect(normaliseAgreement(null)).toEqual([]);
  });
});

describe("the release list and the pipeline", () => {
  it("groups releases by month, keeping the order given", () => {
    const g = monthGroups([{ d: "2026-12-01" }, { d: "2026-11-18" }, { d: "2026-11-09" }, { d: null }], (x) => x.d);
    expect(g.map((x) => [x.label, x.items.length])).toEqual([["December 2026", 1], ["November 2026", 2], ["Undated", 1]]);
  });
  it("lays a release's components on the pipeline, with a gap where it has none", () => {
    const s = pipelineStages([{ family: "intent", version: "2.3.0" }, { family: "reply-writer", version: "0.4.0" }]);
    expect(s.map((x) => x.name)).toEqual(["Suno", "Samjho", "Chuno", "Likho", "Bolo"]);
    expect(s.map((x) => x.component?.version ?? null)).toEqual([null, "2.3.0", null, "0.4.0", null]);
  });
  it("searches version, status and note", () => {
    const m = { version: "2.4.0", status: "stable", note: "Hindi and Hinglish" };
    expect([matchesSearch(m, ""), matchesSearch(m, "2.4"), matchesSearch(m, "STABLE"), matchesSearch(m, "hinglish"), matchesSearch(m, "3.0")]).toEqual([true, true, true, true, false]);
  });
});
