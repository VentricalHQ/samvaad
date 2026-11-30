import { describe, expect, it } from "vitest";
import { compareSemver, newestFirst } from "./semver";

const order = (vs: string[]) => newestFirst(vs.map((v) => ({ v, at: null as string | null })), (x) => x.v, (x) => x.at).map((x) => x.v);

describe("semver order", () => {
  it("is numeric, not alphabetical", () => {
    expect(order(["1.2.0", "1.10.0", "1.9.1", "2.0.0", "1.9.10"])).toEqual(["2.0.0", "1.10.0", "1.9.10", "1.9.1", "1.2.0"]);
  });
  it("puts a pre-release below its release and orders pre-releases by number", () => {
    expect(order(["2.0.0-exp.1", "2.0.0", "2.0.0-exp.10", "2.0.0-exp.4", "2.0.1", "1.2.0"])).toEqual(["2.0.1", "2.0.0", "2.0.0-exp.10", "2.0.0-exp.4", "2.0.0-exp.1", "1.2.0"]);
  });
  it("puts names that are not semver last", () => {
    expect(order(["v4", "1.0.0", "exp-lr-4"])).toEqual(["1.0.0", "v4", "exp-lr-4"]);
    expect(compareSemver("1.0.0", "v4")).toBeGreaterThan(0);
  });
  it("breaks a tie by created_at, newest first", () => {
    const rows = [{ v: "v4", at: "2026-11-01T00:00:00Z" }, { v: "v3", at: "2026-11-20T00:00:00Z" }, { v: "1.0.0", at: null }];
    expect(newestFirst(rows, (r) => r.v, (r) => r.at).map((r) => r.v)).toEqual(["1.0.0", "v3", "v4"]);
  });
  it("does not change the input", () => {
    const input = [{ v: "1.0.0" }, { v: "2.0.0" }];
    newestFirst(input, (r) => r.v, () => null);
    expect(input.map((r) => r.v)).toEqual(["1.0.0", "2.0.0"]);
  });
});
