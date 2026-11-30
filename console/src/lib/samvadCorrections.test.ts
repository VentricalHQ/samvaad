import { describe, expect, it } from "vitest";
import { normaliseCorrections } from "./samvadCorrections";

describe("normaliseCorrections", () => {
  it("reads a list under corrections, items or bare, and drops rows without an id", () => {
    const row = { id: "c1", call_id: "k", turn_index: 3, kind: "move", bot_line: "ask_meter", samvad_line: "ask_roof_combo", right_line: "ask_roof_combo", by: "Asha", status: "pending" };
    expect(normaliseCorrections({ corrections: [row, { kind: "move" }] })).toHaveLength(1);
    expect(normaliseCorrections([row])[0]).toMatchObject({ id: "c1", kind: "move", right_line: "ask_roof_combo", note: null });
    expect(normaliseCorrections({ items: [{ id: "c2", kind: "intent", right_label: "price" }] })[0]).toMatchObject({ kind: "intent", right_label: "price", status: "pending" });
    expect(normaliseCorrections(null)).toEqual([]);
  });
});
