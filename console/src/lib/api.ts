import { detailReason } from "./apiError";
import type { CallSummary, ConvMode, Health, SavedCall } from "./types";

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

export async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, init);
  if (!res.ok) {
    let reason: string | null = null;
    try { reason = detailReason(await res.json()); } catch { /* non-JSON error body */ }
    throw new ApiError(reason ?? res.statusText, res.status);
  }
  return res.status === 204 ? (undefined as T) : (res.json() as Promise<T>);
}

export const send = (method: string, path: string, body?: unknown) =>
  req<unknown>(path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });

const post = (path: string, body?: unknown) => send("POST", path, body);

// A file upload (multipart, field "file"). A refusal (413/422) carries {detail: {code, reason}} and surfaces as its reason.
export async function uploadFile<T>(path: string, file: File): Promise<T> {
  const body = new FormData();
  body.append("file", file, file.name);
  return req<T>(path, { method: "POST", body });
}

export const api = {
  health: () => req<Health>("/health"),
  // samvad_led is sent only to switch it off (the server default is on). model_version picks a Samvaad bundle and script_version a script; left out, the server uses its defaults (the current model, the live script).
  startCall: (lead_name: string, mode: ConvMode, model_version?: string, script_version?: string, samvad_led?: boolean, persona?: string, writer_backend?: string, listener?: string, speed?: string[], writer_version?: string, instruction?: string) => post("/calls", { lead_name, mode, ...(instruction ? { instruction } : {}), ...(persona ? { persona } : {}), ...(writer_backend ? { writer_backend } : {}), ...(writer_version ? { writer_version } : {}), ...(listener ? { listener } : {}), ...(speed?.length ? { speed } : {}), ...(model_version ? { model_version } : {}), ...(script_version ? { script_version } : {}), ...(samvad_led === false ? { samvad_led: false } : {}) }),
  // Warms up the voice for this lead so the first words come out sooner. Fire and forget: the result and any error are ignored,
  // because the call works the same without it. The server dedupes by name, so calling it often is harmless.
  prewarm: (lead_name: string, script_version?: string, persona?: string) => { void send("POST", "/calls/prewarm", { lead_name, ...(script_version ? { script_version } : {}), ...(persona ? { persona } : {}) }).catch(() => undefined); },
  stopCall: () => post("/calls/current/stop"),
  takeOver: () => post("/calls/current/takeover"),
  calls: () => req<CallSummary[]>("/calls"),
  call: (id: string) => req<SavedCall>(`/calls/${encodeURIComponent(id)}`),
  recordingUrl: (id: string) => `/api/calls/${encodeURIComponent(id)}/recording`,
};
