import { req } from "./api";
import { mockVariantWanted } from "./objectionsApi";
import { createModelsMock } from "./modelsMock";
import type { Agreement, Family, LiveAgreement, ModelsApi } from "./models";

const rec = (x: unknown): Record<string, unknown> => (x && typeof x === "object" ? (x as Record<string, unknown>) : {});
const numOrNull = (x: unknown) => (typeof x === "number" && Number.isFinite(x) ? x : null);
const agreement = (x: unknown): Agreement | null => { const r = rec(x); const n = numOrNull(r.n); if (n == null) return null; const a = numOrNull(r.agree) ?? 0; return { n, agree: a, pct: numOrNull(r.pct) ?? (n ? Math.round((a / n) * 1000) / 10 : null), guessing: numOrNull(r.guessing) ?? undefined }; };
export function normaliseAgreement(raw: unknown): LiveAgreement[] {
  const list = Array.isArray(rec(raw).versions) ? (rec(raw).versions as unknown[]) : [];
  return list.map((v) => { const r = rec(v); return { version: String(r.version ?? ""), calls: numOrNull(r.calls), intent: agreement(r.intent), chooser: agreement(r.chooser) }; }).filter((v) => v.version);
}

const query = (o: Record<string, string | boolean | undefined>) => {
  const q = Object.entries(o).filter(([, v]) => v).map(([k, v]) => `${k}=${encodeURIComponent(v === true ? "1" : String(v))}`).join("&");
  return q ? `?${q}` : "";
};

const real: ModelsApi = {
  isMock: false,
  // view=bundles is the default on a new server; an older one ignores it and answers with the one family it has.
  list: ({ all, family, view }) => req(`/models${query({ view, family, all })}`),
  // An older server has no /models/families: the page then shows just the one family it always had.
  families: () => req<{ families: Family[] }>("/models/families").then((r) => r.families, () => []),
  detail: (v, o) => req(`/models/${encodeURIComponent(v)}${query({ family: o?.family, view: o?.view })}`),
  compare: (a, b, family) => req(`/models/compare${query({ a, b, family })}`),
  liveAgreement: () => req<unknown>("/models/live-agreement").then(normaliseAgreement, () => null),
};

let mock: ModelsApi | null = null;
let mockVariant = "";

// Same switch as the other pages: ?mock=1 for the fake, ?mock=slow for a slow server, ?mock=0 off.
export function getModelsApi(): ModelsApi {
  const variant = mockVariantWanted();
  if (!variant) return real;
  if (!mock || variant !== mockVariant) {
    mockVariant = variant;
    mock = createModelsMock(variant === "slow" ? 3000 : 200);
  }
  return mock;
}
