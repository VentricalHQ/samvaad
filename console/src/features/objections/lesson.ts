import { humanize } from "@/lib/format";
import type { ObjEntry } from "@/lib/objections";
import { OBJECTION_TYPES, typeLabel } from "./model";

// What a suggestion in the Review inbox means, in plain words. A "lesson" teaches the bot to recognise a kind of
// remark (it never changes what the bot says); an "answer" is wording the bot may say once approved.

export type LessonKind = "example" | "false_alarm" | "question" | "answer";
export type Finding = NonNullable<ObjEntry["finding"]>;

export const FINDING_LABEL: Record<Finding, string> = {
  missed: "Missed",
  mislabeled: "Mislabeled",
  false_alarm: "False alarm",
  unanswered_question: "Unanswered question",
};

const isTopic = (type: string) => !OBJECTION_TYPES.includes(type); // a Q&A topic, or the inbox topic "questions"

// The finding the reviewer made, or the best guess when the server did not say.
export function findingOf(e: Pick<ObjEntry, "finding" | "kind" | "type">): Finding | null {
  if (e.finding) return e.finding;
  if (e.kind === "rebuttal" || e.kind === "reassure") return null;
  if (e.kind === "negative") return "false_alarm";
  return isTopic(e.type) ? "unanswered_question" : "missed";
}

export function lessonKind(e: Pick<ObjEntry, "finding" | "kind" | "type">): LessonKind {
  if (e.kind === "rebuttal" || e.kind === "reassure") return "answer";
  const f = findingOf(e);
  return f === "false_alarm" ? "false_alarm" : f === "unanswered_question" ? "question" : "example";
}

const topicLabel = (type: string) => (type === "questions" ? "a topic not covered yet" : typeLabel(type));

export type Part = { text: string; bold?: boolean; quote?: boolean };

// The headline: 'Proposed lesson: treat remarks like “…” as **Price**', 'as **NOT Price** (a look-alike)',
// 'as a customer question about **Net metering**', or for an answer 'Proposed answer for **Price**: “…”'.
export function headlineParts(e: Pick<ObjEntry, "finding" | "kind" | "type" | "text">, type: string = e.type): Part[] {
  const k = lessonKind({ ...e, type });
  const label = typeLabel(type);
  if (k === "answer") return [{ text: "Proposed answer for " }, { text: label, bold: true }, { text: ": " }, { text: e.text, quote: true }];
  const lead: Part[] = [{ text: "Proposed lesson:", bold: true }, { text: " treat remarks like " }, { text: e.text, quote: true }];
  if (k === "false_alarm") return [...lead, { text: " as " }, { text: `NOT ${label}`, bold: true }, { text: " (a look-alike)" }];
  if (k === "question") return [...lead, { text: " as a customer question about " }, { text: topicLabel(type), bold: true }];
  return [...lead, { text: " as " }, { text: label, bold: true }];
}

const NOTHING = new Set(["", "nothing", "none", "null"]);
const INTENT_WORDS: Record<string, string> = { answer: "an ordinary answer", other: "something else", dont_know: "a \"don't know\"" };

// What the bot took the remark for. null = the server did not say (older suggestions): show no "bot thought" row.
export function botThought(e: Pick<ObjEntry, "detected">): string | null {
  if (e.detected === undefined) return null;
  if (e.detected === null || NOTHING.has(e.detected.trim().toLowerCase())) return "nothing";
  const d = e.detected.split(":").pop() as string;
  if (INTENT_WORDS[d]) return INTENT_WORDS[d]; // an intent the controller used, not an objection type
  return OBJECTION_TYPES.includes(d) ? typeLabel(d) : humanize(d);
}

// What the reviewer suggests it is. Answers have no "bot thought → reviewer suggests" row.
export function reviewerSuggests(e: Pick<ObjEntry, "finding" | "kind" | "type">, type: string = e.type): string | null {
  const k = lessonKind({ ...e, type });
  if (k === "answer") return null;
  if (k === "false_alarm") return "not an objection (a look-alike)";
  if (k === "question") return type === "questions" ? "a customer question" : `a question about ${typeLabel(type)}`;
  return typeLabel(type);
}

// The helper line under the card. The server's own `effect` wins unless the operator changed the type, in which
// case it would describe the old one.
export function effectText(e: Pick<ObjEntry, "finding" | "kind" | "type" | "effect">, type: string = e.type): string {
  if (e.effect && type === e.type) return e.effect;
  const k = lessonKind({ ...e, type });
  const label = typeLabel(type);
  switch (k) {
    case "example":
      return `Approve adds this as a “${label}” customer example. Similar remarks will be recognised as that. It does not change what the bot says.`;
    case "false_alarm":
      return `Approve adds this as a look-alike that is not “${label}”, so similar remarks are left alone. It does not change what the bot says.`;
    case "question":
      return type === "questions"
        ? "Approve adds this to the questions the bot could not answer yet. Use Edit to pick the topic it belongs to. It does not change what the bot says."
        : `Approve adds this as a question about “${label}”. Similar questions will be recognised as that. It does not change what the bot says.`;
    case "answer":
      return `Approve lets the bot say this when a customer raises “${label}”. Read the wording first: the bot can speak it on a call.`;
  }
}

export const REJECT_TEXT = "Don't learn this; it won't be suggested again.";
