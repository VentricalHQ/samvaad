import { describe, expect, it } from "vitest";
import type { ListenResult } from "@/lib/labs";
import { allAgree, confidenceNote, costFromMessage, fmtMs, paidPicked } from "./model";

const r = (engine: string, text: string, ok = true): ListenResult => ({ engine, label: engine, paid: false, ok, text });

describe("labs model", () => {
  it("formats times", () => {
    expect(fmtMs(null)).toBe("n/a");
    expect(fmtMs(undefined)).toBe("n/a");
    expect(fmtMs(320.4)).toBe("320 ms");
    expect(fmtMs(1234)).toBe("1.2 s");
  });
  it("sees agreement through case, spacing and punctuation, and needs two engines", () => {
    expect(allAgree([r("a", "हाँ, लगा है।"), r("b", "हाँ लगा है")])).toBe(true);
    expect(allAgree([r("a", "हाँ लगा है"), r("b", "हां लगा है")])).toBe(false);
    expect(allAgree([r("a", "x")])).toBe(false);
    expect(allAgree([r("a", "x"), r("b", "", false), r("c", "x")])).toBe(true);
  });
  it("lists the paid engines that were picked", () => {
    const engines = [{ id: "suno", label: "Suno", available: true, paid: false }, { id: "sarvam", label: "Sarvam", available: true, paid: true }];
    expect(paidPicked(engines, ["suno"])).toEqual([]);
    expect(paidPicked(engines, ["suno", "sarvam"]).map((e) => e.id)).toEqual(["sarvam"]);
  });
  it("reads the rupee figure out of the server's message", () => {
    expect(costFromMessage("this run costs about Rs 0.06 (Sarvam): send allow_paid to confirm")).toBe("0.06");
    expect(costFromMessage("no figure here")).toBeNull();
  });
  it("describes confidence", () => {
    expect(confidenceNote({ mean: 0.87, min: 0.4 })).toBe("confidence 87% (weakest word 40%)");
    expect(confidenceNote(undefined)).toBeNull();
  });
});
