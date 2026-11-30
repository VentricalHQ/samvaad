import { describe, expect, it } from "vitest";
import { ScriptEditError } from "./script";
import { createScriptMock } from "./scriptMock";

const ed = (b: Partial<Parameters<ReturnType<typeof createScriptMock>["edit"]>[0]>) => ({ base_version: "1.1.0", note: "", author: "t", confirm_locked: false, changes: [], ...b });

describe("script mock", () => {
  it("lists versions newest first with one live", async () => {
    const l = await createScriptMock().versions();
    expect(l.versions.map((v) => v.version)).toEqual(["1.1.0", "1.0.1", "1.0.0"]);
    expect(l).toMatchObject({ live: "1.0.1", latest: "1.1.0", editable: true });
  });
  it("a text edit is a patch bump, an add is a minor bump, and neither goes live", async () => {
    const api = createScriptMock();
    const m = await api.edit(ed({ changes: [{ line_id: "meter.ask", mood: "normal", op: "set", index: 0, text: "Aapke ghar mein government meter hai kya?" }] }));
    expect(m).toMatchObject({ version: "1.1.1", parent: "1.1.0", is_live: false });
    const m2 = await api.edit(ed({ base_version: "1.1.1", changes: [{ line_id: "meter.ask", mood: "brisk", op: "add", text: "Meter government wala hai?" }] }));
    expect(m2.version).toBe("1.2.0");
    expect((await api.versions()).live).toBe("1.0.1");
  });
  it("rejects with one entry per bad change and saves nothing", async () => {
    const api = createScriptMock();
    const err = await api.edit(ed({ changes: [{ line_id: "bill.ack", mood: "normal", op: "set", index: 0, text: "Achha, theek hai." }, { line_id: "close.thanks", mood: "normal", op: "set", index: 0, text: "Shukriya." }] })).catch((e) => e);
    expect(err).toBeInstanceOf(ScriptEditError);
    expect(err.status).toBe(422);
    expect(err.problems.map((p: { line_id: string }) => p.line_id)).toEqual(["bill.ack", "close.thanks"]);
    expect(err.problems[0].reasons[0]).toMatch(/placeholders missing: \{amount\}/);
    expect(err.problems[1].reasons[0]).toMatch(/locked/);
    expect((await api.versions()).latest).toBe("1.1.0");
  });
  it("lets a locked line through with confirm_locked", async () => {
    const m = await createScriptMock().edit(ed({ confirm_locked: true, changes: [{ line_id: "close.thanks", mood: "normal", op: "set", index: 0, text: "Shukriya, aapka din shubh ho." }] }));
    expect(m).toMatchObject({ version: "1.2.0", bump_reason: "minor: meaning of a locked line changed (close.thanks)" });
  });
  it("bump says what a save would create and saves nothing", async () => {
    const api = createScriptMock();
    expect(await api.bump(ed({ changes: [{ line_id: "meter.ask", mood: "normal", op: "set", index: 0, text: "Aapke ghar mein government meter hai kya?" }] }))).toEqual({ base_version: "1.1.0", next_version: "1.1.1", bump: "patch", reason: "wording (meter.ask)" });
    expect(await api.bump(ed({ changes: [{ line_id: "meter.ask", mood: "brisk", op: "add", text: "Meter government hai?" }] }))).toMatchObject({ next_version: "1.2.0", bump: "minor", reason: "new variant (meter.ask brisk)" });
    expect(await api.bump(ed({ changes: [{ line_id: "bill.ack", mood: "normal", op: "set", index: 0, text: "Achha." }] })).catch((e) => e)).toMatchObject({ status: 422 });
    expect((await api.versions()).latest).toBe("1.1.0");
  });
  it("never empties a mood", async () => {
    const e = await createScriptMock().edit(ed({ changes: [{ line_id: "meter.ask", mood: "continue", op: "remove", index: 0 }] })).catch((x) => x);
    expect(e.problems[0].reasons).toEqual(["at least one variant per mood"]);
  });
  it("answers 409 for a stale base and 403 when read-only", async () => {
    const api = createScriptMock();
    expect(await api.edit(ed({ base_version: "1.0.1" })).catch((e) => e)).toMatchObject({ status: 409, code: "conflict", latest: "1.1.0" });
    expect(await createScriptMock({ readOnly: true }).edit(ed({})).catch((e) => e)).toMatchObject({ status: 403, code: "read_only" });
  });
  it("makes a version live and diffs two versions", async () => {
    const api = createScriptMock();
    await api.makeLive("1.1.0", false);
    expect((await api.versions()).live).toBe("1.1.0");
    const d = await api.diff("1.0.0", "1.0.1");
    expect(d.changed).toHaveLength(1);
    expect(d.changed[0].id).toBe("opening.intro");
  });
});
