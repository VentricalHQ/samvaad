// Pure helpers for the Voice test page.
const hash = (s: string) => { let h = 2166136261; for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); } return h >>> 0; };

// A stable shuffle: the same seed always gives the same order, so a reload does not reshuffle what a rater is comparing.
export function shuffled<T>(items: T[], seed: string, key: (x: T) => string): T[] {
  return [...items].sort((a, b) => hash(seed + key(a)) - hash(seed + key(b)));
}

export type Mine = { scores: Record<string, number>; favourite: string | null };
export const scoreKey = (letter: string, line: string) => `${letter}|${line}`;
export const ratedCount = (m: Mine) => Object.keys(m.scores).length;
export const mean1 = (n: number | null) => (n == null ? "–" : n.toFixed(2));
