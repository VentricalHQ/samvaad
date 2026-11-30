import { mockVariantWanted } from "./objectionsApi";
import { detailReason } from "./apiError";

// Track A's GET/PUT /api/settings. Every setting applies from the next call. Option labels, availability, reasons and cost notes come from the server.
export type SettingOption = { value: string | number | boolean; label: string; available: boolean; reason: string | null; cost_note?: string | null };
export type Setting = {
  value: string | number | boolean | null;
  source?: "settings" | "env" | "default";
  updated_by?: string | null;
  updated_at?: string | null;
  active?: boolean; // false: saved, but nothing reads it yet (the server may say so)
  type?: "bool" | "int" | "float";
  min?: number;
  max?: number;
  options?: SettingOption[];
};
export type Settings = Record<string, Setting>;
export type AuditRow = { key: string; old: unknown; new: unknown; by: string | null; at: string };
export type SettingError = { key: string; reason: string; code: "unknown_key" | "bad_value" | "unavailable" | string };

// The page's sections, in order: what each is called and which settings it holds. A key the server does not send is left out.
export const GROUPS: { title: string; hint?: string; keys: [string, string][] }[] = [
  { title: "Listening", hint: "Who turns the customer's speech into text", keys: [["listener", "Listener"]] },
  { title: "Understanding backup", keys: [["understanding_backup", "When Samvaad Samjho is unsure"]] },
  { title: "Reply writer", keys: [["writer", "Who writes the replies"], ["likho_backup", "Samvaad Likho backup"]] },
  { title: "Voice", keys: [["voice", "Voice"]] },
  { title: "Behaviour", keys: [["samvad_led", "Samvaad-led"], ["experimental_speed", "Experimental speed"]] },
  { title: "Defaults", hint: "What a new call starts with", keys: [["default_persona", "Persona"], ["default_script_family", "Script family"], ["stt_silence_ms", "End of speech (ms of silence)"], ["filler_delay_s", "Filler delay (seconds)"]] },
];
export const LABEL: Record<string, string> = Object.fromEntries(GROUPS.flatMap((g) => g.keys));

// Only what the person changed: a value equal to the saved one is not sent.
export function changesOf(saved: Settings, draft: Record<string, unknown>): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(draft)) if (k in saved && v !== saved[k].value && v !== undefined && !(typeof v === "number" && Number.isNaN(v))) out[k] = v;
  return out;
}

export const valueText = (s: Setting | undefined, v: unknown): string => {
  const o = s?.options?.find((x) => x.value === v);
  return o?.label ?? (typeof v === "boolean" ? (v ? "on" : "off") : v == null ? "—" : String(v));
};

export class SettingsError extends Error {
  constructor(message: string, readonly errors: SettingError[], readonly status: number) { super(message); }
}

const MOCK: Settings = {
  listener: { value: "sarvam", source: "default", options: [{ value: "sarvam", label: "Sarvam", available: true, reason: null, cost_note: "Sarvam ~₹0.30/min" }, { value: "suno", label: "Samvaad Suno", available: false, reason: "The Suno server is not running", cost_note: "Samvaad Suno ₹0" }] },
  writer: { value: "sarvam", source: "settings", updated_by: "ashwin", updated_at: "2026-11-28T10:00:00Z", options: [{ value: "sarvam", label: "Sarvam", available: true, reason: null, cost_note: "~₹0.01/call" }, { value: "likho", label: "Samvaad Likho", available: true, reason: null, cost_note: "₹0" }, { value: "off", label: "Off (approved lines only)", available: true, reason: null, cost_note: "₹0" }] },
  samvad_led: { value: true, type: "bool", source: "default" },
  stt_silence_ms: { value: 500, type: "int", options: [{ value: 400, label: "400 ms", available: true, reason: null, cost_note: "Faster, may cut people off" }, { value: 500, label: "500 ms", available: true, reason: null, cost_note: "" }] },
  filler_delay_s: { value: 1.2, type: "float", min: 0, max: 5 },
};
let mockSettings: Settings = structuredClone(MOCK);
let mockAudit: AuditRow[] = [{ key: "writer", old: "likho", new: "sarvam", by: "ashwin", at: "2026-11-28T10:00:00Z" }];

export const settingsApi = {
  get: async (): Promise<Settings> => {
    if (mockVariantWanted()) return structuredClone(mockSettings);
    const res = await fetch("/api/settings");
    if (!res.ok) throw new Error(res.statusText);
    return ((await res.json()) as { settings: Settings }).settings;
  },
  audit: async (limit = 20): Promise<AuditRow[]> => {
    if (mockVariantWanted()) return mockAudit;
    const res = await fetch(`/api/settings/audit?limit=${limit}`);
    if (!res.ok) throw new Error(res.statusText);
    return (await res.json()) as AuditRow[];
  },
  // All or nothing: a refusal is a 422 with every problem listed, and nothing is saved.
  put: async (changes: Record<string, unknown>, by: string): Promise<Settings> => {
    if (mockVariantWanted()) {
      for (const [k, v] of Object.entries(changes)) { mockAudit = [{ key: k, old: mockSettings[k]?.value, new: v, by, at: new Date().toISOString() }, ...mockAudit]; mockSettings[k] = { ...mockSettings[k], value: v as never, updated_by: by }; }
      return structuredClone(mockSettings);
    }
    const res = await fetch("/api/settings", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ changes, by }) });
    if (res.ok) return ((await res.json()) as { settings: Settings }).settings;
    let body: unknown = null;
    try { body = await res.json(); } catch { /* not JSON */ }
    const errors = ((body as { detail?: { errors?: SettingError[] } } | null)?.detail?.errors ?? []).filter((e) => e && typeof e.key === "string");
    throw new SettingsError(detailReason(body) ?? (errors.map((e) => `${LABEL[e.key] ?? e.key}: ${e.reason}`).join("; ") || res.statusText), errors, res.status);
  },
};
