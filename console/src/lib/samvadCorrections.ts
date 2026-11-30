import { req, send } from "./api";
import { mockVariantWanted } from "./objectionsApi";

// "Samvaad was wrong": a person says what Samvaad should have done. Saved as pending; only approved ones train Samvaad.
export type CorrectionKind = "move" | "intent";
export type NewCorrection = {
  turn_index: number; kind: CorrectionKind; bot_line?: string | null; samvad_line?: string | null; right_line?: string | null; right_label?: string | null;
  samvad_label?: string | null; note?: string; by: string;
};
export type Correction = {
  id: string; call_id: string | null; lead_name: string | null; turn_index: number | null; kind: CorrectionKind; bot_line: string | null; samvad_line: string | null;
  right_line: string | null; right_label: string | null; note: string | null; by: string | null; status: string; created_at: string | number | null;
};

const rec = (x: unknown): Record<string, unknown> => (x && typeof x === "object" ? (x as Record<string, unknown>) : {});
const str = (x: unknown) => (typeof x === "string" && x ? x : null);

export function normaliseCorrections(raw: unknown): Correction[] {
  const r = rec(raw);
  const list = Array.isArray(raw) ? raw : Array.isArray(r.corrections) ? r.corrections : Array.isArray(r.items) ? r.items : [];
  return list.map((c): Correction => {
    const x = rec(c);
    return {
      id: String(x.id ?? ""), call_id: str(x.call_id), lead_name: str(x.lead_name), turn_index: typeof x.turn_index === "number" ? x.turn_index : null,
      kind: x.kind === "intent" ? "intent" : "move", bot_line: str(x.bot_line), samvad_line: str(x.samvad_line), right_line: str(x.right_line), right_label: str(x.right_label),
      note: str(x.note), by: str(x.by), status: str(x.status) ?? "pending", created_at: typeof x.created_at === "number" || typeof x.created_at === "string" ? x.created_at : null,
    };
  }).filter((c) => c.id);
}

export type CorrectionsApi = {
  isMock: boolean;
  submit: (callId: string, c: NewCorrection) => Promise<void>;
  pending: () => Promise<Correction[]>;
  decide: (id: string, status: "approved" | "rejected", by: string) => Promise<void>;
};

const real: CorrectionsApi = {
  isMock: false,
  submit: async (callId, c) => { await send("POST", `/calls/${encodeURIComponent(callId)}/corrections`, c); },
  pending: async () => normaliseCorrections(await req<unknown>("/samvad/corrections?status=pending")),
  decide: async (id, status, by) => { await send("POST", `/samvad/corrections/${encodeURIComponent(id)}`, { status, by }); },
};

// ?mock=1: kept in memory, never written anywhere.
function createMock(): CorrectionsApi {
  const list: Correction[] = [];
  return {
    isMock: true,
    submit: async (callId, c) => { list.push({ id: `m${list.length + 1}`, call_id: callId, lead_name: "Mock lead", turn_index: c.turn_index, kind: c.kind, bot_line: c.bot_line ?? null, samvad_line: c.samvad_line ?? null, right_line: c.right_line ?? null, right_label: c.right_label ?? null, note: c.note ?? null, by: c.by, status: "pending", created_at: Date.now() / 1000 }); },
    pending: async () => list.filter((c) => c.status === "pending"),
    decide: async (id, status) => { const c = list.find((x) => x.id === id); if (c) c.status = status; },
  };
}

let mock: CorrectionsApi | null = null;
export const getCorrectionsApi = (): CorrectionsApi => (mockVariantWanted() ? (mock ??= createMock()) : real);
