import type { ObjEntry, ObjKind, TypeGroups } from "@/lib/objections";
import { typeLabel } from "../objections/model";

// "What did the customer really mean?": the choices on a Review card, and what saving each one does.
//   type:<id>  the remark is that objection, intent or question topic
//   not:<id>   the remark only looks like <id> (a look-alike): teach the bot to leave it alone
//   right      the bot was right all along: reject the lesson
export type Meaning = string; // "type:price" | "not:price" | "right"

export const RIGHT: Meaning = "right";
export const asType = (t: string): Meaning => `type:${t}`;
export const asNot = (t: string): Meaning => `not:${t}`;

// The reviewer's own answer, shown pre-selected.
export function defaultMeaning(e: Pick<ObjEntry, "kind" | "type">): Meaning {
  return e.kind === "negative" ? asNot(e.type) : asType(e.type);
}

export type MeaningGroup = { label: string; options: { value: Meaning; label: string }[] };

// The select's groups: Objections, Intents, Questions, "Just a look-alike", and "The bot was right".
// The entry's own type is always offered, even if the server's list does not mention it.
export function meaningGroups(entry: Pick<ObjEntry, "type">, g: TypeGroups): MeaningGroup[] {
  const known = new Set([...g.objections, ...g.intents, ...g.questions]);
  const questions = known.has(entry.type) ? g.questions : [...g.questions, entry.type];
  // The inbox topic is not a real topic yet: say so, rather than showing the bare word "Questions".
  const opt = (t: string) => ({ value: asType(t), label: t === "questions" ? "Question, topic not chosen yet" : typeLabel(t) });
  const out: MeaningGroup[] = [
    { label: "Objections", options: g.objections.map(opt) },
    { label: "Intents", options: g.intents.map(opt) },
    { label: "Questions", options: questions.map(opt) },
    { label: "Just a look-alike", options: [{ value: asNot(entry.type), label: `Not ${typeLabel(entry.type)}, only sounds like it` }] },
    { label: "No change", options: [{ value: RIGHT, label: "The bot was right" }] },
  ];
  return out.filter((x) => x.options.length > 0);
}

export type Plan =
  | { action: "reject" }
  | { action: "approve"; type?: string; kind?: ObjKind; answer?: { type: string; text: string } };

// What saving does. A look-alike becomes kind negative; any real meaning becomes an example (a look-alike that
// turns out to be real changes kind); "the bot was right" rejects. A typed answer only goes with a real meaning.
export function planSave(entry: Pick<ObjEntry, "type" | "kind">, meaning: Meaning, answerText: string): Plan {
  if (meaning === RIGHT) return { action: "reject" };
  const answer = answerText.trim();
  if (meaning.startsWith("not:")) {
    return { action: "approve", ...(entry.kind !== "negative" ? { kind: "negative" as const } : {}) };
  }
  const type = meaning.slice("type:".length);
  const kind: ObjKind | undefined = entry.kind === "negative" ? "example" : undefined;
  return {
    action: "approve",
    ...(type !== entry.type ? { type } : {}),
    ...(kind ? { kind } : {}),
    ...(answer ? { answer: { type, text: answer } } : {}),
  };
}

// Whether the answer box applies: only when the customer really meant something.
export const takesAnswer = (meaning: Meaning) => meaning.startsWith("type:");

// A one-line description of what Save will do, from the choice (not from the server's sentence).
export function describePlan(entry: Pick<ObjEntry, "type" | "kind">, meaning: Meaning, answerText: string): string {
  const p = planSave(entry, meaning, answerText);
  if (p.action === "reject") return "Rejects this lesson. The bot keeps doing what it did, and this will not be suggested again.";
  const what = meaning.startsWith("not:")
    ? `a look-alike that is not “${typeLabel(entry.type)}”, so similar remarks are left alone`
    : `a “${typeLabel(meaning.slice(5))}” customer example, so similar remarks are recognised as that`;
  return `Saves this as ${what}.${p.answer ? " Your wording goes to Review as a proposed answer for a final approval." : " It does not change what the bot says."}`;
}
