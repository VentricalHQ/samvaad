import { ApiError, req } from "./api";
import { detailReason } from "./apiError";

export type LabEngine = { id: string; label: string; available: boolean; paid: boolean; live?: boolean };
export type SamjhoModel = { version: string; is_current: boolean; status: string; samjho?: string | null; chuno?: string | null; likho?: string | null };
export type Lab = { id: string; title: string; component: string; status: "ready" | "planned"; engines?: LabEngine[]; models?: SamjhoModel[]; default_model?: string | null; stages?: string[]; agent_available?: boolean; default_instruction?: string; agent_cap_inr?: number; scripts?: string[]; labels?: string[]; personas?: string[]; writer_url?: string; writer_available?: boolean };
export type LabsIndex = { max_inr: number; labs: Lab[] };

export type ListenResult = {
  engine: string; label: string; paid: boolean; ok: boolean;
  text?: string; partials?: string[]; first_partial_ms?: number | null; final_ms?: number | null;
  confidence?: { mean: number; min: number }; error?: string;
};
export type ListenRun = { audio_s: number; cost_inr: number; results: ListenResult[] };
export type UnderstandRequest = { text: string; stage?: string; prev?: string; prev_customer?: string; summary?: string; version?: string };
export type UnderstandResult = {
  label: string; confidence: number; ms: number | null; version: string | null; top: { label: string; confidence: number }[];
  intent: string | null; detected: string | null; acts: boolean; min_conf: number; allowed_here: boolean;
  rules: { global: string | null; stage: { intent: string; fields: Record<string, string> } | null };
};
export type StageId = "input" | "listen" | "understand" | "decide" | "choose" | "write" | "speak";
export type StageStatus = "ran" | "skipped" | "fallback" | "planned" | "error";
export type StageResult = { id: StageId; status: StageStatus; ms: number | null; summary: string; detail: Record<string, string | number | boolean | null>; note?: string };
export type PipelineTurn = { text: string; reply: string | null; spoken_line: string | null; stages: StageResult[]; total_ms: number; call: { stage_before: string | null; stage_after: string | null; ended: boolean; outcome: string | null; spent_inr?: number } };
export type PipelineStart = { session_id: string; scripts: string[]; script: string; persona: string | null; opening: string | null; stage: string | null; mode?: "script" | "agent"; spent_inr?: number };
export type PipelineStartRequest = { script?: string; mode?: "script" | "agent"; instruction?: string; leadName?: string; allowPaid?: boolean };
export type LineOption = { id: string; text: string };
export type ChooseRequest = { label: string; candidates: string[]; prev_line?: string; summary?: string; version?: string; script: string };
export type ChooseResult = { id: string | null; score: number; guess: boolean; reason: string | null; ranked: { id: string; score: number; raw: number }[]; chooser_version: string | null; label_support: number; table: number; controller_pick: string; chuno: string | null; texts: Record<string, string> };
export type WriteRequest = { customer: string; label?: string; moves: string[]; script: string; persona: string; stage?: string };
export type WriteResult = { written: string | null; used: boolean; fallback: string; checks: string[]; ms: number; meta: Record<string, string | number | unknown[]> };
export type ListenRequest = { file: File; engines: string[]; channel: number; start?: number; end?: number; allowPaid: boolean };

// Labs only read and run: nothing here saves to a call, the dataset or the models.
export const labsApi = {
  index: () => req<LabsIndex>("/labs"),
  pipelineStart: (r: PipelineStartRequest = {}) => req<PipelineStart>("/labs/pipeline", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ script: r.script || undefined, mode: r.mode, instruction: r.instruction, lead_name: r.leadName, allow_paid: r.allowPaid }) }),
  pipelineEnd: (id: string) => req<void>(`/labs/pipeline/${encodeURIComponent(id)}`, { method: "DELETE" }),
  async pipelineTurn(id: string, input: { text?: string; file?: File; writer?: boolean }): Promise<PipelineTurn> {
    const form = new FormData();
    if (input.text) form.append("text", input.text);
    if (input.file) form.append("file", input.file);
    form.append("writer", input.writer ? "true" : "false");
    const res = await fetch(`/api/labs/pipeline/${encodeURIComponent(id)}/turn`, { method: "POST", body: form });
    if (!res.ok) {
      let reason: string | null = null;
      try { reason = detailReason(await res.json()); } catch { /* non-JSON error body */ }
      throw new ApiError(reason ?? res.statusText, res.status);
    }
    return res.json() as Promise<PipelineTurn>;
  },
  chooseLines: (script: string) => req<{ script: string; table: number; lines: LineOption[] }>(`/labs/choose/lines?script=${encodeURIComponent(script)}`),
  choose: (r: ChooseRequest) => req<ChooseResult>("/labs/choose", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(r) }),
  write: (r: WriteRequest) => req<WriteResult>("/labs/write", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(r) }),
  understand: (r: UnderstandRequest) => req<UnderstandResult>("/labs/understand", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(r) }),
  async listen(r: ListenRequest): Promise<ListenRun> {
    const form = new FormData();
    form.append("file", r.file);
    form.append("engines", r.engines.join(","));
    form.append("channel", String(r.channel));
    if (r.start) form.append("start", String(r.start));
    if (r.end) form.append("end", String(r.end));
    form.append("allow_paid", r.allowPaid ? "true" : "false");
    const res = await fetch("/api/labs/listen", { method: "POST", body: form });
    if (!res.ok) {
      let reason: string | null = null;
      try { reason = detailReason(await res.json()); } catch { /* non-JSON error body */ }
      throw new ApiError(reason ?? res.statusText, res.status);
    }
    return res.json() as Promise<ListenRun>;
  },
};
