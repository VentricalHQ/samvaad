import type { GoldCandidate } from "@/lib/gold";

export const GROUPS: { id: string; title: string; labels: string[] }[] = [
  { id: "answer", title: "Answer", labels: ["answer"] },
  { id: "objections", title: "Objections", labels: ["price", "monsoon", "maintenance", "roof_safety", "think_later", "ask_family", "competitor", "trust", "not_interested"] },
  { id: "questions", title: "Questions", labels: ["question"] },
  { id: "intents", title: "Intents", labels: ["annoyance", "busy", "callback", "complaint", "confused", "dnc", "dont_know", "feedback", "hold", "hurry", "issue", "language", "repeat", "wrong_number", "wrong_person", "already_installed"] },
  { id: "other", title: "Other", labels: ["other"] },
];

export const labelName = (l: string) => l.charAt(0).toUpperCase() + l.slice(1).replace(/_/g, " ");

// The labels the server offers, in the five groups; one it sends that is in none of them goes under Other.
export function groupLabels(labels: string[]): { id: string; title: string; labels: string[] }[] {
  const known = new Set(GROUPS.flatMap((g) => g.labels));
  const extra = labels.filter((l) => !known.has(l));
  return GROUPS.map((g) => ({ ...g, labels: [...g.labels.filter((l) => labels.includes(l)), ...(g.id === "other" ? extra : [])] })).filter((g) => g.labels.length);
}

// Up to nine one-key choices: the AI's guess first, then what is most often right. Keys 1-9 pick them.
const COMMON = ["answer", "other", "question", "price", "think_later", "hurry", "repeat", "not_interested", "ask_family"];
export function quickPicks(llm: string | null, labels: string[], confirmedCounts: Record<string, number> = {}): string[] {
  const byUse = Object.entries(confirmedCounts).sort((a, b) => b[1] - a[1]).map(([l]) => l);
  return [...new Set([...(llm ? [llm] : []), ...byUse, ...COMMON])].filter((l) => labels.includes(l)).slice(0, 9);
}

export type Filter = "todo" | "done" | "skipped" | "all";
export const inFilter = (c: GoldCandidate, f: Filter, skipped: Set<string>) =>
  f === "all" ? true : f === "done" ? !!c.label : f === "skipped" ? !c.label && skipped.has(c.id) : !c.label && !skipped.has(c.id);

// After deciding one, the next to do after it (wrapping), or null when none is left.
export function nextTodo(list: GoldCandidate[], fromId: string, skipped: Set<string>): GoldCandidate | null {
  const i = list.findIndex((c) => c.id === fromId);
  const order = [...list.slice(i + 1), ...list.slice(0, i + 1)];
  return order.find((c) => !c.label && !skipped.has(c.id)) ?? null;
}
