import { describe, expect, it } from "vitest";
import type { ScriptLine } from "@/lib/script";
import { changesFor, chipOf, localProblems, setEdit, splitPlaceholders, splitVariant, stageName, touchesLocked } from "./model";

const line = (over: Partial<ScriptLine> = {}): ScriptLine => ({ id: "a.b", locked: false, placeholders: ["name"], variants: { normal: ["Namaste {name}", "Ji {name}"], brisk: ["Hi {name}"] }, ...over });

describe("splitPlaceholders", () => {
  it("marks {placeholders} and keeps the rest", () => {
    expect(splitPlaceholders("Namaste {name} ji, {slot}")).toEqual([
      { text: "Namaste ", ph: false }, { text: "{name}", ph: true }, { text: " ji, ", ph: false }, { text: "{slot}", ph: true },
    ]);
  });
});

describe("localProblems", () => {
  it("flags a missing placeholder, an empty text and a long one", () => {
    expect(localProblems(line(), "Namaste")).toEqual(["placeholders missing: {name}"]);
    expect(localProblems(line(), "  ")).toEqual(["the text is empty"]);
    expect(localProblems(line(), `{name} ${"ek ".repeat(21)}`)[0]).toMatch(/^too long: 22 words/);
    expect(localProblems(line(), "Namaste {name}")).toEqual([]);
  });
});

describe("chipOf", () => {
  it("names each server reason", () => {
    expect(chipOf("placeholders missing: {name}").label).toBe("Placeholder");
    expect(chipOf("claim check: promises savings").label).toBe("Claim");
    expect(chipOf("too long: 24 words (at most 20)").label).toBe("Length");
    expect(chipOf("Pari speaks in the feminine (karti hoon)").label).toBe("Check gender");
    expect(chipOf("this line is locked ... confirm_locked is needed").label).toBe("Locked");
    expect(chipOf("could not be converted").label).toBe("Not converted");
    expect(chipOf("the text is unchanged").label).toBe("Unchanged");
    expect(chipOf("something else").label).toBe("Check");
  });
});

describe("changesFor", () => {
  it("makes set, add and remove (highest index first) from the edited arrays", () => {
    const l = line();
    expect(changesFor([l], { "a.b": { normal: ["Namaste {name}", "Ji {name} ji"], brisk: ["Hi {name}", "Chalo {name}"] } })).toEqual([
      { line_id: "a.b", mood: "normal", op: "set", index: 1, text: "Ji {name} ji" },
      { line_id: "a.b", mood: "brisk", op: "add", text: "Chalo {name}" },
    ]);
    expect(changesFor([line({ variants: { normal: ["a {name}", "b {name}", "c {name}"] } })], { "a.b": { normal: ["a {name}"] } }).map((c) => [c.op, c.index])).toEqual([["remove", 2], ["remove", 1]]);
  });
  it("says nothing for lines without edits", () => expect(changesFor([line()], {})).toEqual([]));
});

describe("setEdit", () => {
  it("forgets an edit that returns to the saved text", () => {
    const l = line();
    const e = setEdit({}, l, "brisk", ["Hey {name}"]);
    expect(e).toEqual({ "a.b": { brisk: ["Hey {name}"] } });
    expect(setEdit(e, l, "brisk", ["Hi {name}"])).toEqual({});
  });
});

describe("touchesLocked", () => {
  it("is true only when a change is on a locked line", () => {
    const ls = [line({ id: "x", locked: true }), line({ id: "y" })];
    expect(touchesLocked(ls, [{ line_id: "y", mood: "normal" }])).toBe(false);
    expect(touchesLocked(ls, [{ line_id: "x", mood: "normal" }])).toBe(true);
  });
});

describe("labels", () => {
  it("splits diff rows and names stages", () => {
    expect(splitVariant("brisk: Hi there")).toEqual({ mood: "brisk", text: "Hi there" });
    expect(splitVariant("no mood")).toEqual({ mood: "", text: "no mood" });
    expect(stageName("name_match")).toBe("Name match");
    expect(stageName("zzz_new")).toBe("Zzz new");
  });
});

describe("gender slots", () => {
  it("marks a {g:fem|masc} slot with both words", () => {
    expect(splitPlaceholders("समझ {g:सकती|सकता} हूँ {name}")).toEqual([
      { text: "समझ ", ph: false }, { text: "{g:सकती|सकता}", ph: false, slot: ["सकती", "सकता"] }, { text: " हूँ ", ph: false }, { text: "{name}", ph: true },
    ]);
  });
  it("renders the line for Pari or Rohit", async () => {
    const { forGender } = await import("./model");
    expect(forGender("समझ {g:सकती|सकता} हूँ {name}", "f")).toBe("समझ सकती हूँ {name}");
    expect(forGender("समझ {g:सकती|सकता} हूँ", "m")).toBe("समझ सकता हूँ");
  });
});
