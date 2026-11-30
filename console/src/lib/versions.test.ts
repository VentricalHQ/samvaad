import { describe, expect, it } from "vitest";
import { callVersions, scriptLabel, scriptsFor } from "./versions";

const turn = (shadow?: { model_version?: string | null }) => ({ speaker: "customer" as const, text: "x", at: 0, sentiment: null, interrupted: false, latency_ms: null, line_id: null, shadow });

describe("callVersions", () => {
  it("reads the script stamp and the model from the first shadow reading", () => {
    expect(callVersions({ script: { version: "1.0.0", hash: "703f51eb6fa4" }, turns: [turn(), turn({ model_version: "2.0.0" }), turn({ model_version: "2.0.0" })] }))
      .toEqual({ script: { version: "1.0.0", hash: "703f51eb6fa4" }, model: "2.0.0" });
  });
  it("is empty for a call made before versions were recorded", () => {
    expect(callVersions({ turns: [turn(), turn({ model_version: null })] })).toEqual({ script: null, model: null });
  });
});

describe("scriptsFor", () => {
  const scripts = [{ version: "8.0.0", persona: "pari" }, { version: "3.0.0", persona: "rohit" }, { version: "8.1.0", persona: "pari" }];
  it("lists only the scripts written for the persona", () => {
    expect(scriptsFor({ scripts, default_persona: "pari" }, "rohit").map((s) => s.version)).toEqual(["3.0.0"]);
    expect(scriptsFor({ scripts, default_persona: "pari" }, "pari").map((s) => s.version)).toEqual(["8.0.0", "8.1.0"]);
  });
  it("counts a script with no persona as the default persona's", () => {
    const mixed = [{ version: "1.0.0" }, { version: "3.0.0", persona: "rohit" }];
    expect(scriptsFor({ scripts: mixed, default_persona: "pari" }, "pari").map((s) => s.version)).toEqual(["1.0.0"]);
  });
  it("lists everything when the server does not say whose scripts they are", () => {
    const plain = [{ version: "1.0.0" }, { version: "1.1.0" }];
    expect(scriptsFor({ scripts: plain }, "rohit")).toEqual(plain);
    expect(scriptsFor({ scripts: plain }, null)).toEqual(plain);
  });
});

describe("script family", () => {
  it("names the family in the script label", () => {
    expect(scriptLabel({ version: "8.0.0", family: "own", is_live: true })).toBe("Our script 8.0.0 · live");
    expect(scriptLabel({ version: "3.0.0", family: "sop" })).toBe("SOP script 3.0.0");
    expect(scriptLabel({ version: "1.0.0" })).toBe("Script 1.0.0");
  });
});
