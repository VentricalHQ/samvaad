import { describe, expect, it } from "vitest";
import { normaliseResults } from "@/lib/voiceTest";
import { mean1, ratedCount, shuffled } from "./model";

describe("voice test model", () => {
  it("shuffles the same way for the same seed and differently for another", () => {
    const L = ["A", "B", "C", "D", "E", "F"];
    expect(shuffled(L, "x", (v) => v)).toEqual(shuffled(L, "x", (v) => v));
    expect([...shuffled(L, "x", (v) => v)].sort()).toEqual(L);
    expect(shuffled(L, "x", (v) => v)).not.toEqual(shuffled(L, "y", (v) => v));
  });
  it("counts rated clips and formats means", () => {
    expect(ratedCount({ scores: { "A|greeting": 4, "B|close": 2 }, favourite: null })).toBe(2);
    expect(mean1(4.5)).toBe("4.50");
    expect(mean1(null)).toBe("–");
  });
  it("reads the server's results shape", () => {
    const r = normaliseResults({ voices: [{ letter: "A", mean: 4.5, n: 2, lines: { greeting: { mean: 4.5, n: 2 } }, favourites: 1 }, { letter: "B", mean: null, n: 0, lines: {}, favourites: 0 }], raters: 2 });
    expect(r.raters).toBe(2);
    expect(r.voices[0]).toMatchObject({ letter: "A", mean: 4.5, n: 2, favourites: 1 });
    expect(r.voices[1].mean).toBeNull();
  });
});
