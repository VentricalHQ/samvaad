import { ApiError, req } from "./api";
import { detailReason } from "./apiError";

export type LabEngine = { id: string; label: string; available: boolean; paid: boolean; live?: boolean };
export type SamjhoModel = { version: string; is_current: boolean; status: string; samjho?: string | null };
export type Lab = { id: string; title: string; component: string; status: "ready" | "planned"; engines?: LabEngine[]; models?: SamjhoModel[]; default_model?: string | null; stages?: string[] };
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
export type ListenRequest = { file: File; engines: string[]; channel: number; start?: number; end?: number; allowPaid: boolean };

// Labs only read and run: nothing here saves to a call, the dataset or the models.
export const labsApi = {
  index: () => req<LabsIndex>("/labs"),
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
