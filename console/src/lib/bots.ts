import { detailReason } from "./apiError";
import { req } from "./api";

// Bots: Track A's /api/bots. A version's `content` is what a bot is; the server picks the bump (gender/language major, voice minor, tone patch).
export type GoodExample = { customer: string; moves: string; reply: string };
export type BadExample = { reply: string; why: string };
export type Content = {
  name: string; company?: string; gender: string; language: string;
  voice: { tts_speaker: string; voice_id: string | null; pace: number; pitch: number; temperature: number | null; sample_text: string };
  tone: { voice: string; style: string[]; good_examples: GoodExample[]; bad_examples: BadExample[]; warmth: string; formality: string };
};
export type BotScript = { family: string; version: string; label?: string };
export type Bot = { id: string; name: string; gender: string; language: string; live_version: string | null; status?: string | null; voice?: unknown; versions?: number; scripts?: BotScript[] };
export type BotVersion = { version: string; status: string | null; is_live: boolean; note?: string | null; by?: string | null; created_at?: string | null; bump_reason?: string | null; content: Content };
export type Opt = string | { value: string; label?: string };
export type Range = { min: number; max: number } | [number, number];
export type BotOptions = { languages?: Opt[]; genders?: Opt[]; warmth?: Opt[]; formality?: Opt[]; tts_speakers?: Opt[]; ranges?: Record<string, Range>; tts_inr_per_1000_chars?: number };
export type FieldError = { field: string; reason: string };
export type Sample = { audio_b64: string; text: string; chars: number; cost_inr: number | null };

// A refusal: 404, 409 (id taken or a newer version exists), 422 with a reason per field (nothing was saved).
export class BotError extends Error {
  constructor(message: string, readonly status: number, readonly errors: FieldError[] = []) { super(message); }
}

const enc = encodeURIComponent;
async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(`/api${path}`, { method, headers: { "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) });
  if (res.ok) return (res.status === 204 ? undefined : await res.json()) as T;
  let j: unknown = null;
  try { j = await res.json(); } catch { /* not JSON */ }
  const errors = (j as { detail?: { errors?: FieldError[] } } | null)?.detail?.errors ?? [];
  throw new BotError(errors.length ? "Nothing was saved." : detailReason(j) ?? res.statusText, res.status, errors);
}

export const botsApi = {
  options: () => req<BotOptions>("/bots/options"),
  list: () => req<{ bots: Bot[] }>("/bots").then((r) => r.bots ?? []),
  versions: (id: string) => req<BotVersion[]>(`/bots/${enc(id)}/versions`),
  create: (id: string, content: Content, note: string, by: string) => call<BotVersion>("POST", "/bots", { id, content, note, by }),
  save: (id: string, changes: Partial<Content>, base_version: string, note: string, by: string) => call<BotVersion>("PUT", `/bots/${enc(id)}`, { changes, base_version, note, by }),
  markStable: (id: string, version: string, note: string, by: string) => call("POST", `/bots/${enc(id)}/status`, { version, status: "stable", note, by }),
  makeLive: (id: string, version: string, by: string, rollback: boolean) => call("POST", `/bots/${enc(id)}/${rollback ? "rollback" : "live"}`, { version, by }),
  // Paid: only ever called from a click.
  sample: (id: string, version: string, text: string) => call<Sample>("POST", `/bots/${enc(id)}/sample`, { version, text }),
};

export const rupees = (n: number | null | undefined) => (n == null ? "—" : `₹${n < 1 ? n.toFixed(2) : n.toFixed(n < 10 ? 2 : 0)}`);
// Before a click: chars x the per-1000-chars price. null when the server does not say what it charges.
export const sampleEstimate = (chars: number, per1000?: number | null) => (per1000 == null ? null : (chars * per1000) / 1000);
export const optValue = (o: Opt) => (typeof o === "string" ? o : o.value);
export const optLabel = (o: Opt) => (typeof o === "string" ? o : o.label ?? o.value);
export const rangeOf = (r: Range | undefined, fb: [number, number]): [number, number] => (!r ? fb : Array.isArray(r) ? r : [r.min, r.max]);
export function voiceName(v: unknown): string {
  if (typeof v === "string") return v || "—";
  const o = v as { tts_speaker?: string; voice_id?: string | null } | null;
  return o?.voice_id ? `Cloned (${o.voice_id})` : o?.tts_speaker || "—";
}
export const copy = (c: Content): Content => JSON.parse(JSON.stringify(c));
export const sameContent = (a: Content, b: Content) => JSON.stringify(a) === JSON.stringify(b);
// Only the parts that changed, so the server's bump follows what was edited.
export function changesOf(base: Content, d: Content): Partial<Content> {
  const out: Record<string, unknown> = {};
  for (const k of Object.keys(d) as (keyof Content)[]) if (JSON.stringify(base[k]) !== JSON.stringify(d[k])) out[k] = d[k];
  return out as Partial<Content>;
}
export const blankContent = (): Content => ({ name: "", company: "SolarSquare", gender: "", language: "", voice: { tts_speaker: "", voice_id: null, pace: 1, pitch: 0, temperature: null, sample_text: "" }, tone: { voice: "", style: [], good_examples: [], bad_examples: [], warmth: "neutral", formality: "respectful" } });
export const slug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
