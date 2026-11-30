// Who turns the customer's speech into text: Sarvam, or Samvaad Suno. The call record says who was asked and who did it.
export type CallListener = { requested?: string | null; used?: string | null; reason?: string | null; version?: string | null };

export const listenerName = (l?: string | null) => (l === "suno" ? "Samvaad Suno" : l === "sarvam" ? "Sarvam" : l ?? "");

// A notice only when the call did not use who was asked for ("Suno was unavailable, so Sarvam heard this call").
export function listenerNotice(l?: CallListener | null): string | null {
  if (!l?.requested || !l.used || l.requested === l.used) return null;
  const why = l.reason === "suno_unavailable" ? `${listenerName("suno")} was not available` : l.reason ? l.reason.replace(/_/g, " ") : "it was not available";
  return `${why}, so ${listenerName(l.used)} heard this call instead of ${listenerName(l.requested)}.`;
}

// A customer turn's listener and how long the transcript took: "Suno · 310 ms".
export function sttText(listener?: string | null, ms?: number | null): string | null {
  if (!listener && ms == null) return null;
  return [listener ? listenerName(listener).replace(/^Samvaad /, "") : null, ms != null ? `${Math.round(ms)} ms` : null].filter(Boolean).join(" · ");
}
