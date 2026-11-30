import type { DatasetCall, Quality } from "@/lib/dataset";

// "<1%" for a small but real share, so 4 of 4,412 does not read as nothing.
export const pctOf = (n: number, total: number) => { if (total <= 0) return "–"; const p = Math.round((n / total) * 100); return p === 0 && n > 0 ? "<1%" : `${p}%`; };
export const countText = (n: number | null | undefined) => (n == null ? "–" : n.toLocaleString("en-IN"));
const LANG: Record<string, string> = { hi: "Hindi", "hi-Latn": "Hinglish", "hi-en": "Hindi-English", en: "English", mr: "Marathi", "mixed-mr": "Marathi mixed" };
// Language codes in words (Hinglish, not "Hi Latn"); anything else is tidied as usual.
export const langName = (c: string) => LANG[c] ?? nice(c);
export const nice = (s: string) => s.charAt(0).toUpperCase() + s.slice(1).replace(/[_-]/g, " ");

// "12 min", "1 h 05 min", "under a minute": how long a run still has to go.
export function etaText(s: number | null | undefined): string {
  if (s == null || !Number.isFinite(s)) return "–";
  if (s < 60) return "under a minute";
  const m = Math.round(s / 60);
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")} min`;
}
export function lengthText(s: number | null | undefined): string {
  if (s == null) return "–";
  return `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")}`;
}

// The biggest `keep` categories by count, the rest folded into one "Other" row, so a long tail never makes a chart unreadable.
export function topWithOther(data: Record<string, number>, keep = 8): { label: string; n: number; other?: boolean }[] {
  const rows = Object.entries(data).filter(([, n]) => n > 0).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  if (rows.length <= keep + 1) return rows.map(([label, n]) => ({ label, n }));
  const rest = rows.slice(keep).reduce((a, [, n]) => a + n, 0);
  return [...rows.slice(0, keep).map(([label, n]) => ({ label, n })), { label: `Other (${rows.length - keep})`, n: rest, other: true }];
}

export const QUALITY_ORDER: Quality[] = ["good", "average", "bad"];
export const callTitle = (c: DatasetCall) => [c.kind && nice(c.kind), c.source, c.language].filter(Boolean).join(" · ");

// A label count is keyed "kind:label" ("objection:price"): show "Price (objection)". A bare key ("echo_ack") is just tidied.
export function labelName(k: string): string {
  const i = k.indexOf(":");
  return i > 0 ? `${nice(k.slice(i + 1))} (${k.slice(0, i).replace(/_/g, " ")})` : nice(k);
}
