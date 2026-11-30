// The SOP gates as the operator sees them, derived from the live (or saved) call record.
// This only DISPLAYS the picture: the real pass/fail decision is made by the server (flow/rules.py).
export type RowStatus = "pass" | "fail" | "warn" | "pending" | "current";
export type QualRow = { key: string; label: string; status: RowStatus; value: string | null };
export type DetailRow = { label: string; value: string | null };
import { DEFAULT_OPTIONAL_STAGES } from "./callState";
type Fields = Record<string, unknown>;

const inr = (n: number) => `₹${n.toLocaleString("en-IN")}`;
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);

const METER: Record<string, [string, RowStatus]> = {
  self: ["Own name", "pass"], family: ["Family name", "pass"], other_name: ["Other name", "pass"],
  not_sure: ["Not sure", "pass"], none: ["None", "fail"],
  temporary: ["Temporary meter", "warn"], applied: ["Applied", "warn"], will_apply: ["Will apply", "warn"],
};
const ROOF: Record<string, [string, RowStatus]> = {
  rcc: ["RCC", "pass"], tin_square: ["Tin shed, square pipe", "pass"], tin_round: ["Tin shed, round pipe", "fail"],
  tin_unknown: ["Tin shed", "pending"], rbc: ["RBC / brick slab", "fail"], gattarpatti: ["Gattarpatti", "fail"],
  other: ["Other", "warn"],
};
const PROPERTY: Record<string, string> = { independent: "Independent house", apartment: "Apartment", society: "Housing society", commercial: "Commercial" };

function bill(f: Fields): [RowStatus, string | null] {
  const amount = num(f.bill_amount);
  if (amount !== null) return [amount >= 1500 ? "pass" : "fail", inr(amount)];
  if (f.bill_over_1500 === true) return ["pass", "Over ₹1,500"];
  if (f.bill_over_1500 === false) return ["fail", "Under ₹1,500"];
  return ["pending", null];
}
function meter(f: Fields): [RowStatus, string | null] {
  const m = METER[String(f.meter_status)];
  return m ? [m[1], m[0]] : ["pending", null];
}
function roofType(f: Fields): [RowStatus, string | null] {
  const r = ROOF[String(f.roof_type)];
  return r ? [r[1], r[0]] : ["pending", null];
}
function roofArea(f: Fields, flags: string[]): [RowStatus, string | null] {
  const a = num(f.roof_area_sqft);
  if (a !== null) return [a >= 250 ? "pass" : "fail", `${a.toLocaleString("en-IN")} sq ft`];
  if (flags.includes("roof_area_unknown")) return ["warn", "Unknown, verify at visit"];
  return ["pending", null];
}
function ownership(f: Fields): [RowStatus, string | null] {
  const p = String(f.property_type);
  const name = PROPERTY[p];
  if (!name) return ["pending", null];
  if (p === "independent") return ["pass", name];
  if (p === "apartment") {
    if (f.noc_ok === true) return ["pass", "Apartment, NOC OK"];
    if (f.noc_ok === false) return ["fail", "Apartment, no NOC"];
    return ["pending", name];
  }
  return ["warn", name]; // society / commercial: routed to another team
}

// Which gate row a controller stage is asking about.
const STAGE_ROW: Record<string, string> = {
  bill: "bill", meter: "meter", roof_type: "roof_type", roof_pipe: "roof_type", roof_area: "roof_area",
  property: "ownership", noc: "ownership",
};

export function qualificationRows(fields: Fields, flags: string[], currentStage: string | null): QualRow[] {
  const gates: [string, string, [RowStatus, string | null]][] = [
    ["bill", "Bill ≥ ₹1,500", bill(fields)],
    ["meter", "Govt meter", meter(fields)],
    ["roof_type", "Roof type", roofType(fields)],
    ["roof_area", "Roof area ≥ 250 sq ft", roofArea(fields, flags)],
    ["ownership", "Ownership / NOC", ownership(fields)],
  ];
  const open = currentStage ? STAGE_ROW[currentStage] : undefined;
  return gates.map(([key, label, [status, value]]) => ({
    key, label, value, status: status === "pending" && key === open ? "current" : status,
  }));
}

const SLOT: Record<number, string> = { 1: "9:30–11:30 AM", 2: "12:30–2:30 PM", 3: "4–6 PM" };
const text = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v.trim() : null);
const yesNo = (v: unknown): string | null => (v === true ? "Yes" : v === false ? "No" : null);

const NAME_MATCH: Record<string, string> = { self: "Self", family: "Family", other: "Someone else" };
const subsidyOrLoan = (f: Fields) => ({ loan: yesNo(f.loan_interest), subsidy: yesNo(f.subsidy_interest) });

// What an optional stage captured, for the stepper ("—" in the UI when null).
export function optionalStageValue(stage: string, f: Fields): string | null {
  switch (stage) {
    case "discom": return text(f.discom);
    case "timeline": return text(f.timeline);
    case "name_match": return NAME_MATCH[String(f.name_match)] ?? null;
    case "finance": { const { loan, subsidy } = subsidyOrLoan(f); return loan ?? subsidy; }
    default: return null;
  }
}

type Row = DetailRow & { stage: string };

// Details split in two: the ones the call always collects, and the ones only captured if the
// customer mentions them (the optional stages). Which stages are optional comes from the server.
export function detailGroups(f: Fields, callback: string | null, optionalStages: readonly string[]): { core: DetailRow[]; optional: DetailRow[] } {
  const place = [text(f.city), text(f.pincode)].filter(Boolean).join(", ");
  const { loan, subsidy } = subsidyOrLoan(f);
  const slot = num(f.slot);
  const all: Row[] = [
    { stage: "location", label: "City / pincode", value: place || null },
    { stage: "slot", label: "Slot", value: f.slot_none_suits === true ? "None suits" : slot !== null ? (SLOT[slot] ?? String(slot)) : null },
    { stage: "discom", label: "DISCOM", value: text(f.discom) },
    { stage: "name_match", label: "Meter name", value: NAME_MATCH[String(f.name_match)] ?? null },
    { stage: "timeline", label: "Timeline", value: text(f.timeline) },
    { stage: "finance", label: "Loan interest", value: loan },
    { stage: "finance", label: "Subsidy interest", value: subsidy },
  ];
  if (callback) all.push({ stage: "callback_time", label: "Callback", value: callback });
  else if (text(f.callback_time)) all.push({ stage: "callback_time", label: "Callback time", value: text(f.callback_time) });
  const strip = ({ label, value }: Row): DetailRow => ({ label, value });
  return {
    core: all.filter((r) => !optionalStages.includes(r.stage)).map(strip),
    optional: all.filter((r) => optionalStages.includes(r.stage)).map(strip),
  };
}

// Flat list (core first), using the fallback optional list.
export function detailRows(f: Fields, callback: string | null = null): DetailRow[] {
  const g = detailGroups(f, callback, DEFAULT_OPTIONAL_STAGES);
  return [...g.core, ...g.optional];
}
