import type { Tone } from "@/design-system/primitives";

export function humanize(key: string): string {
  const s = key.replace(/_/g, " ").trim().replace(/\b(noc|discom|rcc|sqft)\b/gi, (m) => m.toUpperCase());
  return s.charAt(0).toUpperCase() + s.slice(1);
}

export function formatValue(v: unknown): string {
  if (v === true) return "Yes";
  if (v === false) return "No";
  if (v === null || v === undefined || v === "") return "—";
  if (typeof v === "number") return v.toLocaleString("en-IN");
  return String(v);
}

export function formatTime(epochSeconds: number): string {
  return new Date(epochSeconds * 1000).toLocaleString("en-IN", {
    day: "numeric", month: "short", hour: "numeric", minute: "2-digit",
  });
}

const OUTCOME_LABEL: Record<string, string> = {
  qualified: "Qualified",
  not_qualified: "Not qualified",
  callback: "Callback",
  wrong_number: "Wrong number",
  do_not_call: "Do not call",
  handover: "Handover",
  call_not_connected: "Not connected",
};

export const outcomeLabel = (o: string | null) => (o ? (OUTCOME_LABEL[o] ?? humanize(o)) : "In progress");

export function outcomeTone(o: string | null): Tone {
  switch (o) {
    case "qualified": return "success";
    case "not_qualified": case "do_not_call": return "danger";
    case "callback": case "wrong_number": return "warning";
    case "handover": return "info";
    default: return "neutral";
  }
}

export function sentimentTone(s: string | null): Tone {
  switch (s) {
    case "positive": return "success";
    case "irritated": return "danger";
    case "confused": case "busy": return "warning";
    default: return "neutral";
  }
}

export function initials(name: string | null | undefined): string {
  const parts = (name ?? "").trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "?";
  return (parts[0][0] + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase();
}

// mm:ss (h:mm:ss past an hour)
export function formatClock(totalSeconds: number): string {
  const s = Math.max(0, Math.floor(totalSeconds));
  const h = Math.floor(s / 3600);
  const mm = String(Math.floor((s % 3600) / 60)).padStart(h > 0 ? 2 : 1, "0");
  const ss = String(s % 60).padStart(2, "0");
  return h > 0 ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
}

// What the bot is doing at each controller stage, for the call bar.
const STAGE_LABEL: Record<string, string> = {
  opening: "Opening", interest: "Checking interest", pitch: "Pitching", bill: "Asking: monthly bill",
  meter: "Asking: govt meter", roof_type: "Asking: roof type", roof_pipe: "Asking: pipe type",
  roof_area: "Asking: roof area", property: "Asking: property type", noc: "Asking: ownership / NOC",
  name_match: "Asking: name on meter", discom: "Asking: DISCOM", location: "Asking: city / pincode",
  timeline: "Asking: timeline", finance: "Asking: loan interest", slot: "Offering visit slots",
  close: "Closing", callback_time: "Asking: callback time",
};
export const stageLabel = (stage: string | null) => (stage ? (STAGE_LABEL[stage] ?? humanize(stage)) : "Starting");

export function sentimentDot(s: string | null): string {
  switch (s) {
    case "positive": return "bg-success-fg";
    case "irritated": return "bg-danger-fg";
    case "confused": case "busy": return "bg-warning-fg";
    default: return "bg-subtle";
  }
}

// /api/health sends the raw TTS speaker id ("ritu_hi_customer_warm") or "cloned"; show a friendly name.
export function voiceLabel(voice: string): string {
  if (!voice) return "Voice";
  if (voice === "cloned") return "Voice: cloned";
  const first = voice.split("_")[0];
  return `Voice: ${first.charAt(0).toUpperCase()}${first.slice(1).toLowerCase()}`;
}

export const modeLabel = (m: "script" | "natural" | "agent" | null | undefined) => (m === "natural" ? "Natural AI" : m === "agent" ? "Instruction-led" : "Script");

// "कल शाम पाँच बजे (Fri 27 Nov, 17:00)": the customer's own words plus the resolved time.
export function formatCallback(label?: string | null, at?: string | null): string | null {
  let when: string | null = null;
  if (at) {
    const d = new Date(at);
    when = Number.isNaN(d.getTime())
      ? at
      : `${d.toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" }).replace(",", "")}, ${d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false })}`;
  }
  const l = label?.trim() || null;
  if (l && when) return `${l} (${when})`;
  return l ?? when;
}
