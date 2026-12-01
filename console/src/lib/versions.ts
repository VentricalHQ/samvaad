import { req } from "./api";
import { mockVariantWanted } from "./objectionsApi";
import type { SavedCall } from "./types";

// The script version new calls use, and the shadow model they will run with. Either is null when this server does not say
// (an older server has no /api/script or /api/models): the chips then simply do not show.
export type RunVersions = { script: string | null; model: string | null; chooser: string | null };

export async function fetchRunVersions(): Promise<RunVersions> {
  if (mockVariantWanted()) return { script: "1.0.0", model: "2.0.0", chooser: "1.0.0" };
  const [script, options, families] = await Promise.all([
    req<{ live: string | null }>("/script/versions").then((r) => r.live ?? null, () => null),
    req<{ default_model: string | null }>("/models/options").then((r) => r.default_model ?? null, () => null),
    req<{ families: { family: string; current: string | null }[] }>("/models/families").then((r) => r.families, () => [] as { family: string; current: string | null }[]),
  ]);
  const current = (f: string) => families.find((x) => x.family === f)?.current ?? null;
  // The intent model a call will load (what is on the server) wins; the registry's current is the fallback. The chooser has no file option yet.
  return { script, model: options ?? current("intent"), chooser: current("reply-chooser") };
}

export type CallVersions = { script: { version: string; hash: string | null; family?: string | null } | null; model: string | null };

// What a saved call ran with: record.script, and the model that read its customer turns (turns[].shadow.model_version).
export function callVersions(call: Pick<SavedCall, "script" | "turns">): CallVersions {
  const s = call.script;
  const model = call.turns.find((t) => t.shadow?.model_version)?.shadow?.model_version ?? null;
  return { script: s?.version ? { version: s.version, hash: s.hash ?? null, ...(s.family ? { family: s.family } : {}) } : null, model };
}

// The Samvaad bundles a call can be started with (GET /api/call/options). Null on a server that does not have it: the Call bar
// then shows the plain version chips and starts calls as before.
export type CallModel = { version: string; is_current?: boolean; status?: string | null; components?: Record<string, string> };
// Which script a version belongs to: "own" is ours (the default), "sop" is the SOP script.
export type ScriptFamily = "own" | "sop";
export const scriptFamilyName = (f?: string | null) => (f === "sop" ? "SOP script" : f === "own" ? "Our script" : null);
export type CallScript = { version: string; is_live?: boolean; status?: string | null; note?: string | null; persona?: string | null; family?: ScriptFamily | null }; // persona: whose script it is (none = the default persona)
export type CallOptions = { agent?: { available: boolean; suno_up: boolean; default_instruction: string }; models: CallModel[]; default_model: string | null; scripts: CallScript[]; default_script: string | null; samvad_led?: boolean; default_samvad_led?: boolean; default_persona?: string; writer_backends?: string[]; default_writer_backend?: string; writer_versions?: string[]; samvad_server_up?: boolean | null; samvad_writes?: boolean; default_samvad_writes?: boolean; listeners?: string[]; default_listener?: string; suno_server_up?: boolean | null; speed_switches?: string[]; default_speed?: string[] }; // writer_*: who can write replies; samvad_led: the server has a chooser, so Samvaad can lead

export async function fetchCallOptions(): Promise<CallOptions | null> {
  if (mockVariantWanted()) {
    return { default_model: "2.0.0", default_script: "1.0.0", samvad_led: true, default_samvad_led: true, writer_backends: ["samvad", "sarvam"], default_writer_backend: "sarvam", samvad_server_up: true, samvad_writes: true, default_samvad_writes: true, scripts: [
      { version: "1.0.0", status: "stable", is_live: true },
      { version: "1.1.0", status: "candidate" },
      { version: "0.9.0", status: "deprecated" },
    ], models: [
      { version: "1.1.1", status: "stable", components: { intent: "1.1.1" } },
      { version: "2.0.0", status: "candidate", is_current: true, components: { intent: "2.0.0", "reply-chooser": "1.0.0" } },
    ] };
  }
  try {
    const r = await req<CallOptions>("/call/options");
    const models = Array.isArray(r?.models) ? r.models : [], scripts = (Array.isArray(r?.scripts) ? r.scripts as CallScript[] : []).filter((s) => !s.status || s.status === "stable"); // no call may use a draft
    // Either list can be missing on an older server: each selector shows only when it has something to offer.
    return models.length || scripts.length ? { models, scripts, default_model: r.default_model ?? null, default_script: r.default_script ?? null, samvad_led: r.samvad_led, default_samvad_led: r.default_samvad_led, default_persona: r.default_persona, writer_backends: r.writer_backends, writer_versions: r.writer_versions, default_writer_backend: r.default_writer_backend, samvad_server_up: r.samvad_server_up, samvad_writes: r.samvad_writes, default_samvad_writes: r.default_samvad_writes, listeners: r.listeners, default_listener: r.default_listener, suno_server_up: r.suno_server_up, speed_switches: r.speed_switches, default_speed: r.default_speed } : null;
  } catch { return null; }
}

// The scripts a persona can speak: only those written for it. A server that does not say whose a script is lists them all.
export function scriptsFor(o: Pick<CallOptions, "scripts" | "default_persona">, persona: string | null): CallScript[] {
  if (!persona || !o.scripts.some((s) => s.persona)) return o.scripts;
  return o.scripts.filter((s) => (s.persona ?? o.default_persona ?? "pari") === persona);
}

// "Samvaad 2.0.0 · stable · current": what the selector shows for a bundle.
export const bundleLabel = (m: CallModel) => `Samvaad ${m.version}${m.status ? ` · ${m.status}` : ""}${m.is_current ? " · current" : ""}`;

// "1.0.0 · stable · live": what the script selector shows for a script version.
// Experimental speed-ups a call can switch on (all off by default).
export const SPEED_LABEL: Record<string, string> = { cache: "Prompt cache", first_sentence: "First sentence early", race: "Race backup" };

export const scriptLabel = (s: CallScript) => `${scriptFamilyName(s.family) ?? "Script"} ${s.version}${s.status ? ` · ${s.status}` : ""}${s.is_live ? " · live" : ""}`;
