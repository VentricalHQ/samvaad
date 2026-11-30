import type { Chooser, Turn } from "@/lib/types";

// Samvaad's judgement of one bot line: what the reply chooser would have said, shown under the bot line it judged.
export type Judgement = { customerIndex: number; chooser: Chooser; said: string | null };

// The chooser runs after a customer turn and judges the line the controller picks next. The bot may say a short acknowledgement first
// (ack_bill), so the judgement goes on the bot turn after that customer turn whose line is the controller's pick, else on the first one.
export function judgements(turns: readonly Turn[]): Map<number, Judgement> {
  const out = new Map<number, Judgement>();
  const list = turns.filter(Boolean);
  list.forEach((t, i) => {
    const c = t.chooser;
    if (t.speaker !== "customer" || !c || !c.controller_pick || !c.ranked?.length) return;
    const next: Turn[] = [];
    for (let j = i + 1; j < list.length && list[j].speaker === "bot"; j++) next.push(list[j]);
    const target = next.find((b) => b.line_id === c.controller_pick) ?? next[0];
    if (target) out.set(target.index, { customerIndex: t.index, chooser: c, said: target.line_id });
  });
  return out;
}

export type Review = {
  judged: number; agreed: number; guessing: number; pct: number | null;
  disagreements: { customerIndex: number; botIndex: number | null; bot: string; preferred: string; score: number | null; guess: boolean }[];
  intent: { n: number; agree: number; pct: number | null; differ: { index: number; parser: string; samvad: string }[] };
};

const pct = (a: number, n: number) => (n ? Math.round((a / n) * 1000) / 10 : null);

// The whole call: how often the chooser agreed with the bot, where it did not (the bot picked X, Samvaad preferred Y),
// and how Samvaad's intent reading compares with what the controller took each customer line for.
export function reviewOf(turns: readonly Turn[]): Review {
  const list = turns.filter(Boolean);
  const botOf = new Map<number, number>(); for (const [bot, j] of judgements(list)) botOf.set(j.customerIndex, bot);
  let judged = 0, agreed = 0, guessing = 0;
  const disagreements: Review["disagreements"] = [];
  for (const t of list) {
    const c = t.chooser;
    if (t.speaker !== "customer" || !c || !c.controller_pick) continue;
    judged++;
    if (c.guess) guessing++;
    if (c.agree) agreed++;
    else if (c.agree === false) {
      const top = c.ranked?.[0];
      disagreements.push({ customerIndex: t.index, botIndex: botOf.get(t.index) ?? null, bot: c.controller_pick, preferred: top?.id ?? "", score: top?.score ?? null, guess: !!c.guess });
    }
  }
  let n = 0, a = 0; const differ: Review["intent"]["differ"] = [];
  for (const t of list) {
    const s = t.shadow?.label;
    if (t.speaker !== "customer" || !s || !t.intent) continue;
    n++;
    if (s === t.intent) a++; else differ.push({ index: t.index, parser: t.intent, samvad: s });
  }
  return { judged, agreed, guessing, pct: pct(agreed, judged), disagreements, intent: { n, agree: a, pct: pct(a, n), differ } };
}

// How many replies Samvaad decided, out of those where there was a real choice (no alternative line = no choice). Counted from the
// chooser readings on the customer turns, so it works live; a saved call also carries the server's own count (`samvad`).
export type Share = { choices: number; applied: number; share: number | null };
export function samvadShare(turns: readonly Pick<Turn, "speaker" | "chooser">[]): Share {
  let choices = 0, applied = 0;
  for (const t of turns) {
    const c = t?.chooser;
    if (!c || t.speaker !== "customer" || c.applied === undefined || c.blocked_by === "no_alternative") continue;
    choices++;
    if (c.applied) applied++;
  }
  return { choices, applied, share: choices ? applied / choices : null };
}
export const shareText = (s: Share) => `${s.applied} of ${s.choices}`;
export const shareHint = (s: Share) => (s.share == null ? "Samvaad did not choose between lines on this call" : `${Math.round(s.share * 100)}% of the replies where there was a choice between lines`);
