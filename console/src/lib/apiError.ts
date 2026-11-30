// The server explains a rejection in `detail`. Accept every shape it might use and return a single
// human sentence: a plain string, {reason|message|msg}, or FastAPI's default list of {msg}.
const sentence = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

export function detailReason(body: unknown): string | null {
  if (!body || typeof body !== "object") return null;
  const detail = (body as { detail?: unknown }).detail;
  if (typeof detail === "string") return detail ? sentence(detail) : null;
  if (Array.isArray(detail)) {
    const msgs = detail.map((d) => (d && typeof d === "object" ? (d as { msg?: unknown }).msg : null)).filter((m): m is string => typeof m === "string" && !!m);
    return msgs.length ? sentence(msgs.join("; ")) : null;
  }
  if (detail && typeof detail === "object") {
    const d = detail as { reason?: unknown; message?: unknown; msg?: unknown };
    for (const v of [d.reason, d.message, d.msg]) if (typeof v === "string" && v) return sentence(v);
  }
  return null;
}
