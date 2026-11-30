import { req, send } from "./api";
import { mockVariantWanted } from "./objectionsApi";

export type VtLine = { id: string; text: string };
export type VtVoice = { letter: string; audio: Record<string, string> };
export type VtData = { lines: VtLine[]; voices: VtVoice[] };
export type VtResult = { letter: string; mean: number | null; n: number; favourites: number; lines: Record<string, { mean: number | null; n: number }> };
export type VtResults = { voices: VtResult[]; raters: number };

export type VoiceTestApi = {
  isMock: boolean;
  load: () => Promise<VtData>;
  rate: (rater: string, letter: string, line: string, score: number) => Promise<void>;
  favourite: (rater: string, letter: string) => Promise<void>;
  results: () => Promise<VtResults>;
};

const rec = (x: unknown): Record<string, unknown> => (x && typeof x === "object" ? (x as Record<string, unknown>) : {});
const numOrNull = (x: unknown) => (typeof x === "number" && Number.isFinite(x) ? x : null);

export function normaliseData(raw: unknown): VtData {
  const r = rec(raw);
  const lines = (Array.isArray(r.lines) ? r.lines : []).map((l) => ({ id: String(rec(l).id ?? ""), text: String(rec(l).text ?? "") })).filter((l) => l.id);
  const voices = (Array.isArray(r.voices) ? r.voices : []).map((v) => {
    const x = rec(v), a = rec(x.audio);
    return { letter: String(x.letter ?? ""), audio: Object.fromEntries(Object.entries(a).filter(([, u]) => typeof u === "string")) as Record<string, string> };
  }).filter((v) => v.letter);
  return { lines, voices };
}

export function normaliseResults(raw: unknown): VtResults {
  const r = rec(raw);
  const voices = (Array.isArray(r.voices) ? r.voices : []).map((v) => {
    const x = rec(v);
    const lines: VtResult["lines"] = {};
    for (const [k, y] of Object.entries(rec(x.lines))) lines[k] = { mean: numOrNull(rec(y).mean), n: numOrNull(rec(y).n) ?? 0 };
    return { letter: String(x.letter ?? ""), mean: numOrNull(x.mean), n: numOrNull(x.n) ?? 0, favourites: numOrNull(x.favourites) ?? 0, lines };
  }).filter((v) => v.letter);
  return { voices, raters: numOrNull(r.raters) ?? 0 };
}

const real: VoiceTestApi = {
  isMock: false,
  load: async () => normaliseData(await req<unknown>("/voice-test")),
  rate: async (rater, letter, line, score) => { await send("POST", "/voice-test/rating", { rater, letter, line, score }); },
  favourite: async (rater, letter) => { await send("POST", "/voice-test/rating", { rater, favourite: letter }); },
  results: async () => normaliseResults(await req<unknown>("/voice-test/results")),
};

// A fake with no audio, kept in memory (never writes anywhere): ?mock=1
function createMock(): VoiceTestApi {
  const ids = ["greeting", "pitch_visit", "ask_bill", "rebuttal", "echo_ask", "close"];
  const texts = ["Namaste, this is Pari from SolarSquare.", "Can we visit your roof this week?", "What is your monthly electricity bill?", "I understand, many people feel that way.", "So the bill is about three thousand, right?", "Thank you for your time. Have a good day."];
  const letters = ["A", "B", "C", "D", "E", "F"];
  const scores = new Map<string, number>(), favs = new Map<string, string>();
  return {
    isMock: true,
    load: async () => ({ lines: ids.map((id, i) => ({ id, text: texts[i] })), voices: letters.map((letter) => ({ letter, audio: {} })) }),
    rate: async (rater, letter, line, score) => { scores.set(`${rater}|${letter}|${line}`, score); },
    favourite: async (rater, letter) => { favs.set(rater, letter); },
    results: async () => {
      const raters = new Set([...scores.keys()].map((k) => k.split("|")[0]));
      return { raters: raters.size, voices: letters.map((letter) => {
        const mine = [...scores].filter(([k]) => k.split("|")[1] === letter).map(([, s]) => s);
        const lines: VtResult["lines"] = {};
        for (const id of ids) { const s = [...scores].filter(([k]) => k.endsWith(`|${letter}|${id}`)).map(([, v]) => v); lines[id] = { mean: s.length ? s.reduce((a, b) => a + b, 0) / s.length : null, n: s.length }; }
        return { letter, mean: mine.length ? mine.reduce((a, b) => a + b, 0) / mine.length : null, n: mine.length, favourites: [...favs.values()].filter((f) => f === letter).length, lines };
      }) };
    },
  };
}

let mock: VoiceTestApi | null = null;
export function getVoiceTestApi(): VoiceTestApi {
  if (!mockVariantWanted()) return real;
  return (mock ??= createMock());
}
