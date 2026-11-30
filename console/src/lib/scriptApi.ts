import { detailReason } from "./apiError";
import { ApiError, req } from "./api";
import { mockVariantWanted } from "./objectionsApi";
import { createScriptMock } from "./scriptMock";
import { ScriptEditError, type BumpPreview, type EditBody, type EditProblem, type Preview, type ScriptApi, type VersionDetail, type VersionList, type VersionMeta, type VersionStats } from "./script";

const json = (method: string, body: unknown): RequestInit => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

// Spoken preview of a line: GET /api/script/preview?text= answers with audio.
function previewReal(text: string, tone?: string): Preview {
  const ctl = new AbortController();
  let audio: HTMLAudioElement | null = null;
  const ended = (async () => {
    const res = await fetch(`/api/script/preview?text=${encodeURIComponent(text)}${tone ? `&tone=${encodeURIComponent(tone)}` : ""}`, { signal: ctl.signal });
    if (!res.ok) {
      let reason: string | null = null;
      try { reason = detailReason(await res.json()); } catch { /* not JSON */ }
      throw new Error(reason ?? "Preview is not available");
    }
    const url = URL.createObjectURL(await res.blob());
    audio = new Audio(url);
    await new Promise<void>((resolve, reject) => {
      audio!.onended = () => resolve();
      audio!.onerror = () => reject(new Error("Preview is not available"));
      audio!.play().catch(reject);
    }).finally(() => URL.revokeObjectURL(url));
  })().catch((e) => { if (ctl.signal.aborted) return; throw e; });
  return { stop: () => { ctl.abort(); audio?.pause(); }, ended };
}

// edit and bump share their body and their errors: 422 invalid (per-line reasons), 409 conflict, 403 read_only.
async function post<T>(path: string, b: EditBody): Promise<T> {
  const res = await fetch(path, json("POST", b));
  if (res.ok) return (await res.json()) as T;
  let body: unknown = null;
  try { body = await res.json(); } catch { /* not JSON */ }
  const d = (body as { detail?: { code?: string; errors?: EditProblem[]; latest?: string } } | null)?.detail;
  throw new ScriptEditError(detailReason(body) ?? res.statusText, res.status, d?.code ?? "error", d?.errors ?? [], d?.latest);
}

const savedAuthor = () => { try { return localStorage.getItem("voice.script.author") ?? ""; } catch { return ""; } };

const real: ScriptApi = {
  isMock: false,
  versions: () => req<VersionList>("/script/versions"),
  version: (v) => req<VersionDetail>(`/script/version/${encodeURIComponent(v)}`),
  diff: (a, b) => req(`/script/diff?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`),
  edit: (b) => post<VersionMeta>("/api/script/edit", b),
  bump: (b) => post<BumpPreview>("/api/script/bump", b),
  makeLive: (v, rollback) => req<VersionMeta>(`/script/${rollback ? "rollback" : "live"}`, json("POST", { version: v })),
  markStable: (v, note) => req<VersionMeta>("/script/status", json("POST", { version: v, status: "stable", note, by: savedAuthor() || "console" })),
  // The per-version report; an older server answers 404, which just means "not offered".
  stats: async () => {
    try {
      const r = await req<{ versions: VersionStats[] }>("/script/stats");
      return r.versions;
    } catch (e) {
      if (e instanceof ApiError && (e.status === 404 || e.status === 405)) return null;
      throw e;
    }
  },
  preview: previewReal,
};

let mock: ScriptApi | null = null;
let mockVariant = "";

// Same switch as Objections: ?mock=1 for the fake, ?mock=readonly for a server with no database, ?mock=slow, ?mock=0 off.
export function getScriptApi(): ScriptApi {
  const variant = mockVariantWanted();
  if (!variant) return real;
  if (!mock || variant !== mockVariant) {
    mockVariant = variant;
    mock = createScriptMock({ readOnly: variant === "readonly", delayMs: variant === "slow" ? 3000 : 250 });
  }
  return mock;
}
