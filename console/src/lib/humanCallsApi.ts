import { ApiError, req, send, uploadFile } from "./api";
import type { HcEstimate, HcItem, HcRecord, HumanCallsApi } from "./humanCalls";
import { createMockHumanCalls } from "./humanCallsMock";
import { mockVariantWanted } from "./objectionsApi";

const real: HumanCallsApi = {
  isMock: false,
  estimate: (file) => uploadFile<HcEstimate>("/human-calls?dry_run=1", file),
  upload: (file) => uploadFile<HcRecord>("/human-calls", file),
  list: async () => (await req<{ items: HcItem[] }>("/human-calls")).items,
  get: (id) => req<HcRecord>(`/human-calls/${encodeURIComponent(id)}`),
  remove: async (id) => { await send("DELETE", `/human-calls/${encodeURIComponent(id)}`); },
  audioUrl: (id) => `/api/human-calls/${encodeURIComponent(id)}/audio`,
};

let mock: HumanCallsApi | null = null;

// The same ?mock=1 switch as the objections page; the real API otherwise.
export function getHumanCallsApi(): HumanCallsApi {
  if (!mockVariantWanted()) return real;
  return (mock ??= createMockHumanCalls());
}

// A 404 for an unknown call is the one error a page treats as "gone", not as a failure.
export const isNotFound = (e: unknown) => e instanceof ApiError && e.status === 404;
