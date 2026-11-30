import { describe, expect, it } from "vitest";
import { detailGroups, detailRows, optionalStageValue, qualificationRows } from "./qualify";

const row = (rows: ReturnType<typeof qualificationRows>, key: string) => rows.find((r) => r.key === key)!;

describe("qualificationRows", () => {
  it("lists the five gates in SOP order, all pending for an empty record", () => {
    const rows = qualificationRows({}, [], null);
    expect(rows.map((r) => r.key)).toEqual(["bill", "meter", "roof_type", "roof_area", "ownership"]);
    expect(rows.every((r) => r.status === "pending" && r.value === null)).toBe(true);
  });

  it("bill: 1,500 passes, 1,499 fails, a yes/no answer counts", () => {
    expect(row(qualificationRows({ bill_amount: 3000 }, [], null), "bill")).toMatchObject({ status: "pass", value: "₹3,000" });
    expect(row(qualificationRows({ bill_amount: 1500 }, [], null), "bill").status).toBe("pass");
    expect(row(qualificationRows({ bill_amount: 1499 }, [], null), "bill").status).toBe("fail");
    expect(row(qualificationRows({ bill_over_1500: true }, [], null), "bill").status).toBe("pass");
    expect(row(qualificationRows({ bill_over_1500: false }, [], null), "bill").status).toBe("fail");
  });

  it("meter: none fails, follow-up meters warn, other names pass", () => {
    expect(row(qualificationRows({ meter_status: "none" }, [], null), "meter").status).toBe("fail");
    expect(row(qualificationRows({ meter_status: "applied" }, [], null), "meter").status).toBe("warn");
    expect(row(qualificationRows({ meter_status: "self" }, [], null), "meter")).toMatchObject({ status: "pass", value: "Own name" });
    expect(row(qualificationRows({ meter_status: "other_name" }, [], null), "meter").status).toBe("pass");
  });

  it("roof type: RCC passes, round pipe and RBC fail, unknown tin stays open", () => {
    expect(row(qualificationRows({ roof_type: "rcc" }, [], null), "roof_type")).toMatchObject({ status: "pass", value: "RCC" });
    expect(row(qualificationRows({ roof_type: "tin_square" }, [], null), "roof_type").status).toBe("pass");
    expect(row(qualificationRows({ roof_type: "tin_round" }, [], null), "roof_type").status).toBe("fail");
    expect(row(qualificationRows({ roof_type: "rbc" }, [], null), "roof_type").status).toBe("fail");
    expect(row(qualificationRows({ roof_type: "tin_unknown" }, [], null), "roof_type").status).toBe("pending");
  });

  it("roof area: 250 passes, 249 fails, unknown is flagged to verify", () => {
    expect(row(qualificationRows({ roof_area_sqft: 270 }, [], null), "roof_area")).toMatchObject({ status: "pass", value: "270 sq ft" });
    expect(row(qualificationRows({ roof_area_sqft: 250 }, [], null), "roof_area").status).toBe("pass");
    expect(row(qualificationRows({ roof_area_sqft: 249 }, [], null), "roof_area").status).toBe("fail");
    expect(row(qualificationRows({}, ["roof_area_unknown"], null), "roof_area").status).toBe("warn");
  });

  it("ownership: independent passes, apartment needs the NOC, society is routed", () => {
    expect(row(qualificationRows({ property_type: "independent" }, [], null), "ownership").status).toBe("pass");
    expect(row(qualificationRows({ property_type: "apartment", noc_ok: false }, [], null), "ownership").status).toBe("fail");
    expect(row(qualificationRows({ property_type: "apartment", noc_ok: true }, [], null), "ownership").status).toBe("pass");
    expect(row(qualificationRows({ property_type: "apartment" }, [], null), "ownership").status).toBe("pending");
    expect(row(qualificationRows({ property_type: "society" }, [], null), "ownership").status).toBe("warn");
  });

  it("marks the open row for the current stage as current, never a decided row", () => {
    expect(row(qualificationRows({}, [], "roof_pipe"), "roof_type").status).toBe("current");
    expect(row(qualificationRows({}, [], "noc"), "ownership").status).toBe("current");
    expect(row(qualificationRows({ bill_amount: 3000 }, [], "bill"), "bill").status).toBe("pass");
    expect(qualificationRows({}, [], "discom").every((r) => r.status === "pending")).toBe(true);
  });
});

describe("detailRows callback", () => {
  it("shows the resolved callback, replacing the raw callback time", () => {
    const rows = detailRows({ callback_time: "kal shaam" }, "kal shaam (Fri 27 Nov, 17:00)");
    expect(rows.find((r) => r.label === "Callback")?.value).toBe("kal shaam (Fri 27 Nov, 17:00)");
    expect(rows.some((r) => r.label === "Callback time")).toBe(false);
  });
  it("falls back to the raw callback time when nothing was resolved", () => {
    expect(detailRows({ callback_time: "kal shaam" }).find((r) => r.label === "Callback time")?.value).toBe("kal shaam");
  });
});

describe("detailRows", () => {
  it("shows placeholders until values arrive and labels the slot", () => {
    expect(detailRows({}).every((r) => r.value === null)).toBe(true);
    const d = detailRows({ discom: "MSEDCL", city: "Pune", pincode: "411001", slot: 2, loan_interest: true });
    const by = (label: string) => d.find((r) => r.label === label)?.value;
    expect(by("DISCOM")).toBe("MSEDCL");
    expect(by("City / pincode")).toBe("Pune, 411001");
    expect(by("Slot")).toBe("12:30–2:30 PM");
    expect(by("Loan interest")).toBe("Yes");
  });
});

describe("detailGroups: optional stages go under 'if mentioned'", () => {
  const fields = { discom: "MSEDCL", city: "Pune", slot: 2, loan_interest: true, name_match: "family" };
  it("splits core details from the optional ones, driven by the optional stage list", () => {
    const g = detailGroups(fields, null, ["name_match", "discom", "timeline", "finance"]);
    expect(g.core.map((r) => r.label)).toEqual(["City / pincode", "Slot"]);
    expect(g.optional.map((r) => r.label)).toEqual(["DISCOM", "Meter name", "Timeline", "Loan interest", "Subsidy interest"]);
    expect(g.optional.find((r) => r.label === "Meter name")?.value).toBe("Family");
    expect(g.optional.find((r) => r.label === "Timeline")?.value).toBeNull();
  });
  it("a stage that is not optional stays in the core list", () => {
    const g = detailGroups(fields, null, ["timeline"]);
    expect(g.core.map((r) => r.label)).toContain("DISCOM");
    expect(g.optional.map((r) => r.label)).toEqual(["Timeline"]);
  });
  it("keeps the callback in the core list", () => {
    expect(detailGroups({}, "kal shaam", []).core.some((r) => r.label === "Callback")).toBe(true);
  });
});

describe("optionalStageValue", () => {
  it("reads the value an optional stage captured, or null", () => {
    expect(optionalStageValue("discom", { discom: "MSEDCL" })).toBe("MSEDCL");
    expect(optionalStageValue("timeline", { timeline: "is mahine" })).toBe("is mahine");
    expect(optionalStageValue("name_match", { name_match: "self" })).toBe("Self");
    expect(optionalStageValue("finance", { loan_interest: false })).toBe("No");
    expect(optionalStageValue("finance", { subsidy_interest: true })).toBe("Yes");
    expect(optionalStageValue("discom", {})).toBeNull();
  });
});
