import { ApiError } from "./api";
import type { HcAnalysis, HcEstimate, HcItem, HcRecord, HcTurn, HumanCallsApi } from "./humanCalls";

const TURNS: HcTurn[] = [
  { speaker: "agent", text: "Namaste Rakesh ji, main Amit bol raha hoon SolarSquare se. Aapne solar ke baare mein enquiry ki thi.", start_s: 0.5 },
  { speaker: "customer", text: "haan ji, bataiye", start_s: 8.1 },
  { speaker: "agent", text: "Aapka mahine ka bijli bill kitna aata hai approx?", start_s: 10.4 },
  { speaker: "customer", text: "teen hazaar ke around aata hai, par yeh solar toh bahut mehenga hota hai na", start_s: 15.2 },
  { speaker: "agent", text: "Bilkul sahi baat hai, sab yahi sochte hain. Isiliye pehle hum ghar aakar dekhte hain, koi zimmedari nahi hoti. Aap bas dekh lijiye, phir faisla aapka.", start_s: 22.0 },
  { speaker: "customer", text: "achha, aur panel kitne saal chalte hain?", start_s: 33.6 },
  { speaker: "agent", text: "Panel kai saal chalte hain, iski poori jaankari expert visit par milti hai. Kal subah ya shaam, kab aana theek rahega?", start_s: 38.0 },
  { speaker: "customer", text: "main sochkar bataunga, beta se puchna padega", start_s: 47.5 },
  { speaker: "agent", text: "Koi baat nahi ji, aap araam se baat kar lijiye. Main kal subah ek baar phone kar lunga, theek hai?", start_s: 53.0 },
  { speaker: "customer", text: "haan theek hai", start_s: 61.0 },
];

const ANALYSIS: HcAnalysis = {
  flow: ["Greeted by name and reminded the customer of the enquiry", "Asked the monthly bill early", "Handled a price worry before pitching", "Answered a product question briefly", "Agreed a follow-up call instead of pushing"],
  objections: [
    { turn_index: 3, customer_text: "yeh solar toh bahut mehenga hota hai na", type: "price", agent_response_text: "Bilkul sahi baat hai, sab yahi sochte hain. Isiliye pehle hum ghar aakar dekhte hain, koi zimmedari nahi hoti.", outcome_after: "recovered" },
    { turn_index: 7, customer_text: "main sochkar bataunga, beta se puchna padega", type: "ask_family", agent_response_text: "Koi baat nahi ji, aap araam se baat kar lijiye. Main kal subah ek baar phone kar lunga, theek hai?", outcome_after: "recovered" },
  ],
  questions: [{ turn_index: 5, text: "panel kitne saal chalte hain?", topic: "warranty_general", agent_answer_text: "Panel kai saal chalte hain, iski poori jaankari expert visit par milti hai." }],
  rapport_phrases: ["Bilkul sahi baat hai, sab yahi sochte hain.", "Koi zimmedari nahi hoti, aap bas dekh lijiye.", "Koi baat nahi ji, aap araam se baat kar lijiye."],
  outcome: "callback",
  bot_comparison: [
    { turn_index: 3, kind: "objection", type: "price", human_line: "Bilkul sahi baat hai, sab yahi sochte hain. Isiliye pehle hum ghar aakar dekhte hain, koi zimmedari nahi hoti.", bot_line: "Samajh sakti hoon. Pehle visit par expert aapko poori detail bata denge, koi charge nahi.", verdict: "human_better" },
    { turn_index: 5, kind: "question", type: "warranty_general", human_line: "Panel kai saal chalte hain, iski poori jaankari expert visit par milti hai.", bot_line: "Panel kai saal chalte hain, expert visit par poori jaankari denge.", verdict: "similar" },
    { turn_index: 7, kind: "objection", type: "ask_family", human_line: "Koi baat nahi ji, aap araam se baat kar lijiye. Main kal subah ek baar phone kar lunga, theek hai?", bot_line: "Zaroor, aap family se baat kar lijiye. Kya main kal is time dobara call kar sakti hoon?", verdict: "bot_better" },
  ],
};

const DONE = (id: string, filename: string, createdAt: string): HcRecord => ({
  id, filename, status: "done", created_at: createdAt, duration_s: 192, estimate_inr: 2.12, error: null, turns: TURNS,
  cost: { stt_inr: 1.89, analysis_inr: 0.14, total_inr: 2.03 },
  suggestions: [
    { id: "s1", type: "price", kind: "rebuttal", text: "Bilkul sahi baat hai, sab yahi sochte hain. Pehle hum ghar aakar dekhte hain, koi zimmedari nahi.", turn_index: 4 },
    { id: "s2", type: "ask_family", kind: "example", text: "main sochkar bataunga, beta se puchna padega", turn_index: 7 },
  ],
  dropped: [{ turn_index: 6, type: "warranty_general", kind: "rebuttal", text: "Panel 25 saal chalte hain", why: "mentions a number" }],
  analysis: ANALYSIS,
});

const toItem = (r: HcRecord): HcItem => ({
  id: r.id, filename: r.filename, status: r.status, created_at: r.created_at, duration_s: r.duration_s, estimate_inr: r.estimate_inr,
  cost_inr: r.cost?.total_inr ?? null, suggestions: r.suggestions?.length ?? 0, outcome: r.analysis?.outcome ?? null, error: r.error,
});

const MAX_S = 20 * 60;

// An in-memory stand-in for /api/human-calls. An upload walks through queued, transcribing, analysing and done on a
// timer, so the progress UI can be seen working.
export function createMockHumanCalls(opts: { delayMs?: number; stepMs?: number } = {}): HumanCallsApi & { reset(): void } {
  const delayMs = opts.delayMs ?? 300;
  const stepMs = opts.stepMs ?? 2200;
  let n = 0;
  let records: HcRecord[] = [];
  const wait = () => new Promise<void>((r) => setTimeout(r, delayMs));
  const find = (id: string) => {
    const r = records.find((x) => x.id === id);
    if (!r) throw new ApiError("no such human call", 404);
    return r;
  };
  const duration = (f: File) => Math.max(20, Math.round(f.size / 16000));
  const inr = (d: number) => Math.round((d / 60 * 0.59 + 0.14) * 100) / 100;
  const ok = (f: File): void => {
    const ext = f.name.toLowerCase().slice(f.name.lastIndexOf("."));
    if (![".mp3", ".wav", ".m4a"].includes(ext)) throw new ApiError("use an mp3, wav or m4a recording", 422);
    if (duration(f) > MAX_S) throw new ApiError(`this recording is ${Math.round(duration(f) / 60)} minutes; the limit is 20`, 422);
  };

  function reset() {
    n = 0;
    records = [
      DONE("hc-demo1", "Rakesh_Sharma_call.mp3", new Date(Date.now() - 5 * 3600_000).toISOString()),
      { ...DONE("hc-demo2", "second_call.m4a", new Date(Date.now() - 26 * 3600_000).toISOString()), status: "failed", error: "The recording could not be transcribed (unreadable audio).", turns: null, cost: null, suggestions: null, dropped: null, analysis: null },
    ];
  }
  reset();

  return {
    isMock: true,
    reset,
    async estimate(file: File): Promise<HcEstimate> { await wait(); ok(file); return { duration_s: duration(file), estimate_inr: inr(duration(file)) }; },
    async upload(file: File): Promise<HcRecord> {
      await wait();
      ok(file);
      const id = `hc-new${++n}`;
      const d = duration(file);
      const rec: HcRecord = { id, filename: file.name, status: "queued", created_at: new Date().toISOString(), duration_s: d, estimate_inr: inr(d), error: null, turns: null, cost: null, suggestions: null, dropped: null, analysis: null };
      records = [rec, ...records];
      const set = (patch: Partial<HcRecord>) => { records = records.map((r) => (r.id === id ? { ...r, ...patch } : r)); };
      setTimeout(() => set({ status: "transcribing" }), stepMs);
      setTimeout(() => set({ status: "analysing", turns: TURNS }), stepMs * 2);
      setTimeout(() => { const full = DONE(id, file.name, rec.created_at); set({ ...full, duration_s: d, estimate_inr: rec.estimate_inr }); }, stepMs * 3);
      return { ...rec };
    },
    async list(): Promise<HcItem[]> { await wait(); return records.map(toItem); },
    async get(id: string): Promise<HcRecord> { await wait(); return { ...find(id) }; },
    async remove(id: string): Promise<void> { await wait(); find(id); records = records.filter((r) => r.id !== id); },
    audioUrl: (id: string) => `/api/human-calls/${encodeURIComponent(id)}/audio`,
  };
}
