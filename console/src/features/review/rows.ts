import type { ObjEntry } from "@/lib/objections";
import { botThought, reviewerSuggests } from "../objections/lesson";
import { sourceOf, typeLabel } from "../objections/model";

export type Kind = "lesson" | "answer";
export type SourceKind = "bot" | "human" | "other";
export type Flag = { label: string; detail: string | null; tone: "warning" | "danger" };

export const kindOf = (e: Pick<ObjEntry, "kind">): Kind => (e.kind === "rebuttal" || e.kind === "reassure" ? "answer" : "lesson");
export const KIND_SAYS: Record<Kind, { pill: string; says: string }> = {
  lesson: { pill: "Lesson", says: "the bot will RECOGNISE this" },
  answer: { pill: "Proposed answer", says: "the bot will SAY this" },
};

export function sourceKind(e: Pick<ObjEntry, "source" | "created_by">): SourceKind {
  const s = sourceOf(e as ObjEntry);
  return s === "real_call" ? "bot" : s === "human_call" ? "human" : "other";
}
export const SOURCE_PILL: Record<SourceKind, string> = { bot: "Bot call", human: "Human call", other: "" };

// The reviewer's guess in a few words, for the one-line row.
export function guessOf(e: ObjEntry): string {
  if (kindOf(e) === "answer") return `Answer for ${typeLabel(e.type)}`;
  return reviewerSuggests(e) ?? typeLabel(e.type);
}
export const thoughtOf = (e: ObjEntry) => botThought(e);

// Warning chips parsed from the reason: "Check gender", "Check: may have dropped …" and "Not converted: …". The reason can hold
// several sentences ("Not converted: x. Check gender"); whatever is not a flag stays as the plain reason.
export function flagsOf(reason: string | null | undefined): { flags: Flag[]; plain: string | null } {
  if (!reason) return { flags: [], plain: null };
  const flags: Flag[] = [];
  const rest: string[] = [];
  for (const part of reason.split(/\.\s+|\.$/).map((s) => s.trim()).filter(Boolean)) {
    if (/^not converted/i.test(part)) flags.push({ label: "Not converted", detail: part.replace(/^not converted:?\s*/i, "") || null, tone: "danger" });
    else if (/^check:?\s*may have dropped/i.test(part)) flags.push({ label: "Check: may have dropped", detail: part.replace(/^check:?\s*may have dropped:?\s*/i, "") || null, tone: "warning" });
    else if (/^check gender/i.test(part)) flags.push({ label: "Check gender", detail: part.replace(/^check gender:?\s*/i, "") || null, tone: "warning" });
    else rest.push(part);
  }
  return { flags, plain: rest.length ? rest.join(". ") : null };
}

export type Filters = { kind: "all" | Kind; source: "all" | SourceKind };
export const NO_FILTERS: Filters = { kind: "all", source: "all" };
export const matches = (e: ObjEntry, f: Filters) => (f.kind === "all" || kindOf(e) === f.kind) && (f.source === "all" || sourceKind(e) === f.source);
