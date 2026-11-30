import { req } from "./api";
import { mockVariantWanted } from "./objectionsApi";
import { createDatasetMock } from "./datasetMock";
import { type CallFilters, type DatasetApi, normaliseCall, normaliseDetail, normalisePipeline, normaliseSummary } from "./dataset";

const query = (o: Record<string, string | number | undefined>) => {
  const q = Object.entries(o).filter(([, v]) => v !== undefined && v !== "").map(([k, v]) => `${k}=${encodeURIComponent(String(v))}`).join("&");
  return q ? `?${q}` : "";
};

const real: DatasetApi = {
  isMock: false,
  summary: async () => normaliseSummary(await req<unknown>("/dataset/summary")),
  calls: async (f: CallFilters, offset, limit) => {
    const r = await req<{ total?: number; items?: unknown[]; calls?: unknown[] }>(`/dataset/calls${query({ source: f.source, call_kind: f.kind, language: f.language, quality: f.quality, labelled: f.labelled, offset, limit })}`);
    const rows = r.items ?? r.calls ?? [];
    return { total: typeof r.total === "number" ? r.total : rows.length, calls: rows.map(normaliseCall) };
  },
  call: async (id) => normaliseDetail(await req<unknown>(`/dataset/calls/${encodeURIComponent(id)}`)),
  pipeline: async () => normalisePipeline(await req<unknown>("/dataset/pipeline")),
};

let mock: DatasetApi | null = null;
let mockVariant = "";

// ?mock=1 for the fake with a run in progress, ?mock=idle for no run, ?mock=0 for the server.
export function getDatasetApi(): DatasetApi {
  const variant = mockVariantWanted();
  if (!variant) return real;
  if (!mock || variant !== mockVariant) { mockVariant = variant; mock = createDatasetMock({ idle: variant === "idle", delayMs: variant === "slow" ? 3000 : 150 }); }
  return mock;
}
