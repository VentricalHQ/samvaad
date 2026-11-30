import { req } from "./api";

// Who can speak on a call: Track A's GET /api/personas. `has_live_script`: a call with this persona can start.
export type Persona = { id: string; name: string; gender: string; has_live_script: boolean; live_script: string | null; scripts?: { family: string; version: string; label?: string }[] };
export type PersonaList = { personas: Persona[]; default: string };

// null when the server has no personas endpoint (an older server): the call page then shows no picker and sends no persona.
export const fetchPersonas = (): Promise<PersonaList | null> => req<PersonaList>("/personas").then((r) => (r.personas?.length ? r : null), () => null);

export const NO_SCRIPT = "No stable script yet";

// "Hear voice": lines already recorded for the persona's live script (no live TTS). Empty when it has none yet.
export type VoiceSample = { kind: string; line_id: string; text: string; url: string };
export const fetchSamples = (id: string): Promise<VoiceSample[]> => req<VoiceSample[]>(`/personas/${encodeURIComponent(id)}/samples`);
export const NO_SAMPLE = "No recorded sample yet";
