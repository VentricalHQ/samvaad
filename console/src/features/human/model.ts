import type { HcComparison, HcItem, HcOutcome, HcRecord, HcStatus, HcTurn, HcVerdict } from "@/lib/humanCalls";
import type { EntryContext } from "@/lib/objections";
import type { CallSummary, Turn } from "@/lib/types";

// ---- choosing a file --------------------------------------------------------------------------

export const ACCEPT = ".mp3,.wav,.m4a,audio/mpeg,audio/wav,audio/x-wav,audio/mp4,audio/x-m4a";
export const MAX_BYTES = 50 * 1024 * 1024;
export const MAX_MINUTES = 20;
const EXTENSIONS = [".mp3", ".wav", ".m4a"];

// A first check in the browser, so an obviously wrong file never travels. The server has the final say
// (it measures the real duration and format).
export function checkFile(f: { name: string; size: number }): string | null {
  const ext = f.name.toLowerCase().slice(f.name.lastIndexOf("."));
  if (!f.name.includes(".") || !EXTENSIONS.includes(ext)) return "Use an mp3, wav or m4a recording.";
  if (f.size === 0) return "That file is empty.";
  if (f.size > MAX_BYTES) return `That file is over ${MAX_BYTES / 1024 / 1024} MB.`;
  return null;
}

export function formatSize(bytes: number): string {
  return bytes >= 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

// ---- progress ---------------------------------------------------------------------------------

export const STEPS: HcStatus[] = ["queued", "transcribing", "analysing", "done"];
const STATUS_LABEL: Record<HcStatus, string> = {
  queued: "Waiting to start",
  transcribing: "Transcribing the call",
  analysing: "Reading it for lessons",
  done: "Done",
  failed: "Failed",
};
export const statusLabel = (s: HcStatus) => STATUS_LABEL[s] ?? s;
export const isTerminal = (s: HcStatus) => s === "done" || s === "failed";

// 0..3 along queued -> transcribing -> analysing -> done; -1 for a failure.
export function stepOf(s: HcStatus): number {
  return s === "failed" ? -1 : STEPS.indexOf(s);
}

// Apply a `human_call` event to a list item (events carry only id, status and a suggestion count).
export function applyEvent(item: HcItem, ev: { id: string; status: HcStatus; suggestions?: number }): HcItem {
  if (item.id !== ev.id) return item;
  return { ...item, status: ev.status, suggestions: ev.status === "done" && ev.suggestions != null ? ev.suggestions : item.suggestions };
}

// ---- outcomes and labels ----------------------------------------------------------------------

export type Tone = "success" | "warning" | "danger" | "neutral" | "info";
const OUTCOME: Record<HcOutcome, [Tone, string]> = {
  meeting_booked: ["success", "Meeting booked"],
  callback: ["warning", "Callback"],
  not_interested: ["danger", "Not interested"],
  no_decision: ["neutral", "No decision"],
  other: ["neutral", "Other"],
  unclear: ["neutral", "Unclear"],
};
export const humanOutcome = (o: HcOutcome | string | null): { tone: Tone; label: string } => {
  const x = o ? OUTCOME[o as HcOutcome] : undefined;
  return x ? { tone: x[0], label: x[1] } : { tone: "neutral", label: o ? String(o) : "—" };
};

const VERDICT: Record<HcVerdict, [Tone, string]> = {
  human_better: ["warning", "Human did better"],
  bot_better: ["success", "Bot did better"],
  similar: ["neutral", "About the same"],
};
export const verdict = (v: HcVerdict | string): { tone: Tone; label: string } => {
  const x = VERDICT[v as HcVerdict];
  return x ? { tone: x[0], label: x[1] } : { tone: "neutral", label: String(v) };
};

export function verdictCounts(items: readonly Pick<HcComparison, "verdict">[]): Record<HcVerdict, number> {
  const c: Record<HcVerdict, number> = { human_better: 0, bot_better: 0, similar: 0 };
  for (const i of items) if (i.verdict in c) c[i.verdict] += 1;
  return c;
}

export const SPEAKER_LABEL = { agent: "Agent (human)", customer: "Customer" } as const;

// ---- shaping data for the existing components -------------------------------------------------

export const stripExt = (filename: string) => filename.replace(/\.[^.]+$/, "");

export function toEpochSeconds(iso: string | number): number {
  if (typeof iso === "number") return iso;
  const t = Date.parse(iso);
  return Number.isFinite(t) ? t / 1000 : 0;
}

// A human call as a History list row. `outcome` is left empty: the list shows the human outcome vocabulary itself.
export function historyRow(item: HcItem): CallSummary & { human: true; humanOutcome: HcOutcome | null; status: HcStatus } {
  const started = toEpochSeconds(item.created_at);
  return {
    id: item.id,
    name: stripExt(item.filename),
    started_at: started,
    outcome: null,
    sub_outcome: null,
    score: null,
    ended_at: item.duration_s != null ? started + item.duration_s : null,
    suggestions: item.suggestions,
    human: true,
    humanOutcome: item.outcome,
    status: item.status,
    duration_s: item.duration_s,
  };
}

// The transcript as the shared Conversation component draws it: the human agent on the left, the customer on the right.
export function mapTurns(turns: readonly HcTurn[]): Turn[] {
  return turns.map((t, index) => ({
    index, speaker: t.speaker === "agent" ? "bot" : "customer", text: t.text, at: t.start_s,
    sentiment: null, interrupted: false, latency_ms: null, line_id: null,
  }));
}

// Seconds into the recording at which each turn starts (the server gives start_s directly).
export const offsetsOf = (turns: readonly HcTurn[]) => turns.map((t) => Math.max(0, t.start_s));

// What a suggestion from a human call is about: the customer line and the agent line before it. The call is not in
// the bot's call store, so this comes from the human-call record, not from /api/objections/{id}/context.
export function contextFromHuman(rec: Pick<HcRecord, "id" | "filename" | "turns" | "created_at">, turnIndex: number): EntryContext | null {
  const turns = rec.turns ?? [];
  const line = turns[turnIndex];
  if (!line) return null;
  const before = turnIndex > 0 ? turns[turnIndex - 1] : null;
  const after = turns[turnIndex + 1] ?? null;
  const side = (t: HcTurn) => ({ speaker: (t.speaker === "agent" ? "bot" : "customer") as "bot" | "customer", text: t.text });
  return {
    call_id: rec.id, turn_index: turnIndex, lead_name: stripExt(rec.filename), started_at: toEpochSeconds(rec.created_at),
    before: before ? side(before) : null, line: side(line), after: after ? side(after) : null,
  };
}

export const isHumanCallId = (id: string) => id.startsWith("hc-");
