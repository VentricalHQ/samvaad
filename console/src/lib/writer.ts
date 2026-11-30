// Who wrote each bot reply when the reply writer is on (Track B, TECH-91): `turn.writer` on bot turns the writer was asked about.
// backend_used: samvad = Samvaad's own model wrote it, sarvam = Samvaad failed and the Sarvam backup wrote it, script = both failed and the approved line was said.
export type WriterBackend = "samvad" | "sarvam" | "script";
export type WriterInfo = {
  source?: "written" | "fallback";
  backend_used: WriterBackend;
  attempts?: { backend: string; reason: string | null; ms?: number | null; raced?: boolean }[];
  reason?: string | null;
  ms?: number | null;
  cost_inr?: number | null;
  writer_version?: string | null; // the Samvaad Likho version that answered; absent on the default server
  writer_url?: string | null;
};
export type WriterUsed = { samvad: number; sarvam: number; script: number };

export const writerLabel = (w: WriterInfo): string => (w.backend_used === "samvad" ? "written by Samvaad" : w.backend_used === "sarvam" ? "Sarvam backup" : "script");

// "slow" / "error:Timeout" / "check:<problems>" / "unavailable" / "no_time", in words.
export function reasonText(r: string | null | undefined): string {
  if (!r) return "";
  if (r === "slow") return "too slow";
  if (r === "unavailable") return "not available";
  if (r === "no_time") return "no time left";
  if (r.startsWith("error:")) return `error (${r.slice(6)})`;
  if (r.startsWith("check:")) return `its check failed (${r.slice(6)})`;
  return r;
}

const who = (b: string) => (b === "samvad" ? "Likho" : b === "sarvam" ? "Sarvam" : b);
function outcome(a: { backend: string; reason: string | null; raced?: boolean }, used: string): string {
  const r = a.reason;
  if (!r) return a.backend === used ? (a.raced ? "won" : "wrote it") : "answered";
  if (r === "lost_race") return "lost the race";
  if (r.startsWith("check:")) return `refused: ${r.slice(6)}`;
  if (r.startsWith("skipped:")) return `not asked: ${r.slice(8)}`;
  return reasonText(r);
}
// "Likho 612 ms lost the race · Sarvam 540 ms won": each writer tried on a turn. Only when there is something to say (more than one tried, or a race).
export function attemptsLine(w: WriterInfo | null | undefined): string | null {
  const a = w?.attempts ?? [];
  if (!w || a.length === 0 || (a.length < 2 && !a.some((x) => x.raced))) return null;
  return a.map((x) => `${who(x.backend)}${x.ms != null ? ` ${Math.round(x.ms)} ms` : ""} ${outcome(x, w.backend_used)}`).join(" · ");
}

// What the speed switches change, on a bot turn: "speech 310 ms · total 920 ms".
export function timingsText(t?: { tts_ms?: number | null; total_ms?: number | null } | null): string | null {
  const p = [t?.tts_ms != null ? `speech ${Math.round(t.tts_ms)} ms` : null, t?.total_ms != null ? `total ${Math.round(t.total_ms)} ms` : null].filter(Boolean);
  return p.length ? p.join(" · ") : null;
}

// The hover text: how long the writer took and, when Samvaad did not write it, why not.
export function writerTitle(w: WriterInfo): string {
  const parts = [w.ms != null ? `Writer took ${Math.round(w.ms)} ms` : null];
  for (const a of w.attempts ?? []) if (a.reason) parts.push(`${a.backend === "samvad" ? "Samvaad" : "Sarvam"}: ${reasonText(a.reason)}`);
  if (w.cost_inr) parts.push(`₹${w.cost_inr.toFixed(2)}`);
  return parts.filter(Boolean).join(" · ") || writerLabel(w);
}

// Who said the replies the writer was asked about, counted from the turns (works live; a saved call also carries `writer_used`).
export function writerUsed(turns: readonly { writer?: WriterInfo | null }[]): WriterUsed {
  const out: WriterUsed = { samvad: 0, sarvam: 0, script: 0 };
  for (const t of turns) if (t?.writer) out[t.writer.backend_used]++;
  return out;
}
export const writerTotal = (u: WriterUsed) => u.samvad + u.sarvam + u.script;
