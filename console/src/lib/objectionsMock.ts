import { ApiError } from "./api";
import type { AnalyzeResult, CallLearning, EntryContext, ReviewedItem, EntryPatch, EvalResult, LearningRun, Library, NewEntry, ObjEntry, ObjectionsApi, ObjKind, SearchHit, SuggestRequest, VariantStat } from "./objections";

const INTENTS = ["annoyance", "feedback", "hurry", "hold", "callback", "dont_know", "dnc", "wrong_person", "repeat"];
export const TYPES = ["price", "monsoon", "maintenance", "roof_safety", "think_later", "ask_family", "competitor", "trust", "not_interested", ...INTENTS, "net_metering", "price_total", "questions"];
const FLOWS = ["lead_qualification", "meeting_confirmation", "dev_confirmation"];

// Bot-spoken kinds may not state prices, savings, discounts or subsidy figures, or any number (the real server is just as strict).
const CLAIM = /\d|₹|\brs\.?\s*\d|\d\s*%|\bdiscount\b|\bsubsidy\b|सब्सिडी|गारंटी|\bguarantee\b|\bgst\b/i;
const SPOKEN: ObjKind[] = ["rebuttal", "reassure"];

const SEED: [string, ObjKind, string, string][] = [
  ["price", "example", "bahut mehenga lag raha hai", "approved"],
  ["price", "example", "itna paisa nahi hai abhi", "approved"],
  ["price", "example", "budget se bahar hai yeh", "suggested"],
  ["price", "negative", "kitne ka padega, bata do", "approved"],
  ["price", "negative", "EMI ka option hai kya?", "approved"],
  ["price", "rebuttal", "Samajh sakti hoon. Pehle visit par expert aapko poori detail bata denge, koi charge nahi.", "approved"],
  ["price", "rebuttal", "Bilkul, isiliye hum pehle chhat dekhte hain. Expert visit mein sab clear ho jata hai.", "approved"],
  ["price", "rebuttal", "Koi baat nahi, aap araam se soch lijiye. Visit free hai.", "approved"],
  ["price", "rebuttal", "Samajh sakti hoon. Expert visit par aap poori detail khud dekh lenge.", "suggested"],
  ["price", "reassure", "Aap bina kisi jaldi ke dekh lijiye, visit mein koi commitment nahi hai.", "approved"],
  ["monsoon", "example", "barish mein toh kaam nahi karega na?", "approved"],
  ["monsoon", "example", "baadal mein bijli kaise banegi", "suggested"],
  ["monsoon", "negative", "installation kitne din mein hota hai?", "approved"],
  ["monsoon", "rebuttal", "Panel baadal mein bhi chalte hain, bas thodi kam bijli banti hai. Expert visit par samjha denge.", "approved"],
  ["maintenance", "example", "baad mein dekhbhal kaun karega?", "approved"],
  ["maintenance", "rebuttal", "Saaf-safai aur dekhbhal ke baare mein expert visit par aapko poori jaankari denge.", "approved"],
  ["roof_safety", "example", "chhat mein leakage ho gayi toh?", "approved"],
  ["roof_safety", "example", "chhat kamzor hai, bojh utha payegi?", "approved"],
  ["think_later", "example", "main sochkar bataunga", "approved"],
  ["think_later", "example", "baad mein baat karte hain", "approved"],
  ["think_later", "negative", "abhi busy hoon, shaam ko call karna", "approved"],
  ["ask_family", "example", "beta se puchna padega", "approved"],
  ["ask_family", "example", "ghar mein sabse baat karke batata hoon", "suggested"],
  ["competitor", "example", "Tata Power se baat chal rahi hai", "approved"],
  ["competitor", "negative", "Tata ka bill aata hai har mahine", "approved"],
  ["trust", "example", "kya yeh company bharosemand hai?", "approved"],
  ["trust", "example", "pehle bahut log thag chuke hain", "approved"],
  ["not_interested", "example", "mujhe interest nahi hai", "approved"],
  ["not_interested", "example", "nahi chahiye, dobara call mat karna", "approved"],
];

// Suggestions "learned from real calls": the customer line that triggered each, and the call (these ids are
// the replay calls in data/calls, so "Open call" really opens them in History).
const FROM_CALLS: { type: string; kind: ObjKind; text: string; reason: string; call_id: string; turn_index: number; before: string; finding: NonNullable<ObjEntry["finding"]>; detected: string; effect?: string }[] = [
  { type: "price", kind: "example", text: "haan ji, bill bahut aata hai", reason: "The customer named cost as the reason they are looking at solar, then asked nothing else.", call_id: "demo1", turn_index: 3, before: "Aap solar explore kar rahe the, sahi?", finding: "missed", detected: "nothing" },
  { type: "maintenance", kind: "negative", text: "haan mere naam pe hai, lanter ki chhat hai", reason: "Sounds like a worry about the roof but is a plain answer to the meter question.", call_id: "demo1", turn_index: 7, before: "Achha, teen hazaar ka bill, theek hai. Kya aapke ghar mein government meter laga hai?", finding: "false_alarm", detected: "maintenance", effect: "Approve adds this as a look-alike that is NOT a maintenance worry. Similar answers about the roof will stop being taken for one. It does not change what the bot says." },
  { type: "think_later", kind: "example", text: "dopahar wala", reason: "The customer picked a slot, but the bot read it as asking the family.", call_id: "demo1", turn_index: 11, before: "Kal ke liye teen slot hain: subah, dopahar ya shaam. Kaunsa theek rahega?", finding: "mislabeled", detected: "ask_family" },
  { type: "questions", kind: "example", text: "kya panel ki warranty milti hai?", reason: "A real question the bot did not answer; it moved on to the next step.", call_id: "demo1", turn_index: 5, before: "Aapki chhat kitne square feet ki hogi?", finding: "unanswered_question", detected: "nothing" },
];
// Suggestions learned from the (mock) uploaded human call hc-demo1: they point at its transcript, not at a bot call.
const FROM_HUMAN: { type: string; kind: ObjKind; text: string; reason: string; turn_index: number; finding: NonNullable<ObjEntry["finding"]>; detected: string }[] = [
  { type: "price", kind: "example", text: "yeh solar toh bahut mehenga hota hai na", reason: "The human caller handled this price worry well and the customer carried on.", turn_index: 3, finding: "missed", detected: "nothing" },
  { type: "ask_family", kind: "example", text: "main sochkar bataunga, beta se puchna padega", reason: "A family-check remark the caller turned into a follow-up call.", turn_index: 7, finding: "missed", detected: "think_later" },
];

// The Q&A bank: each topic is a type; its phrasings are examples and its one approved answer is a rebuttal.
const QA: [string, ObjKind, string, boolean?][] = [
  ["net_metering", "example", "net metering kya hota hai?"], ["net_metering", "example", "bijli wapas grid ko bech sakte hain?"],
  ["net_metering", "rebuttal", "Net metering mein jo extra bijli banti hai woh grid ko jaati hai. Process expert visit par samjhaya jayega.", true],
  ["price_total", "example", "total kharcha kitna aayega?"], ["price_total", "example", "poora system kitne ka padta hai?"],
  ["price_total", "rebuttal", "Kharcha aapki chhat aur zaroorat par depend karta hai. Expert visit par poori detail milegi.", true],
];

const POOL: Record<ObjKind, string[]> = {
  example: ["thoda zyada lag raha hai", "abhi iska time nahi hai", "pehle dusri jagah se pata karunga", "ghar walon se poochna hai", "kuch samajh nahi aa raha", "kal baat karte hain", "yeh sab kaam ka nahi lagta", "pehle kisi aur ko laga hua dekhna hai"],
  negative: ["kitna time lagega?", "kaun si company hai aapki?", "visit kab hoga?", "mera bill kitna aata hai, dekhna padega", "aap kahan se bol rahe ho?", "panel kitne saal chalte hain?", "kya aap mujhe WhatsApp bhej sakte ho?", "ghar par kaun aayega?"],
  rebuttal: ["Bilkul theek hai, visit mein expert aapke sawaal ka jawab denge. Kya kal ka slot theek rahega?", "Samajh sakti hoon. Visit free hai, aap dekh kar hi faisla lijiye.", "Aapki chinta sahi hai. Expert visit par ghar ki chhat dekh kar batayenge."],
  reassure: ["Koi jaldi nahi hai, aap araam se soch lijiye. Visit mein koi commitment nahi.", "Main samajh sakti hoon. Aap chahein toh pehle expert se sawaal pooch lijiye.", "Aapko jo suit kare, wahi slot rakh lete hain."],
};

const EVAL: EvalResult = {
  ran_at: "2026-11-26T14:05:00+05:30",
  cost_inr: 3.1,
  cases: 312,
  per_type: [
    ["price", 52, 47, 4, 5], ["monsoon", 28, 25, 1, 3], ["maintenance", 24, 19, 2, 5], ["roof_safety", 26, 20, 5, 6],
    ["think_later", 44, 41, 6, 3], ["ask_family", 38, 37, 1, 1], ["competitor", 30, 27, 0, 3], ["trust", 22, 14, 3, 8], ["not_interested", 48, 46, 2, 2],
  ].map(([type, n, tp, fp, fn]) => ({ type: type as string, n: n as number, tp: tp as number, fp: fp as number, fn: fn as number, precision: (tp as number) / ((tp as number) + (fp as number)), recall: (tp as number) / ((tp as number) + (fn as number)) })),
  hard_negatives: {
    total: 60,
    false_alarms: [
      { text: "kitna time lagega install mein?", taken_for: "think_later" },
      { text: "abhi busy hoon, shaam ko call karna", taken_for: "think_later" },
      { text: "Tata ka bill aata hai har mahine", taken_for: "competitor" },
    ],
  },
  confusion: [
    { expected: "trust", taken_for: "none", count: 5, examples: ["pehle bahut log thag chuke hain", "kaise maan loon ki sach hai"] },
    { expected: "roof_safety", taken_for: "maintenance", count: 4, examples: ["chhat ko nuksan toh nahi hoga?"] },
    { expected: "maintenance", taken_for: "price", count: 2, examples: ["dekhbhal ka kharcha kitna hoga"] },
    { expected: "think_later", taken_for: "ask_family", count: 3, examples: ["sabse puch ke baad mein bataunga"] },
  ],
};

export function createMockApi(opts: { delayMs?: number; empty?: boolean } = {}): ObjectionsApi & { reset(): void } {
  const delayMs = opts.delayMs ?? 350;
  let n = 0;
  let items: ObjEntry[] = [];
  let last: EvalResult | null = null;
  const nowIso = () => new Date().toISOString();
  const nextId = () => `obj_${++n}`;
  const wait = () => new Promise<void>((r) => setTimeout(r, delayMs));
  const make = (type: string, kind: ObjKind, text: string, status: ObjEntry["status"], by: string, flows = ["all"]): ObjEntry =>
    ({ id: nextId(), type, flows, kind, text, status, created_by: by, updated_at: nowIso() });
  // Stand-in for the server's conversion of a proposed answer to the bot's Devanagari style: Latin text gets a fake
  // Devanagari prefix (and keeps what was typed); text containing "noconvert" simulates a failed conversion.
  const convert = (kind: ObjKind, raw: string): Pick<ObjEntry, "text" | "original_text" | "reason"> => {
    const text = raw.trim();
    if (kind !== "rebuttal" && kind !== "reassure") return { text };
    if (/noconvert/i.test(text)) return { text, reason: "Not converted: the language model did not answer" };
    if (/[\u0900-\u097F]/.test(text) || !/[A-Za-z]/.test(text)) return { text };
    return { text: `जी, ${text}`, original_text: text };
  };
  const check = (kind: ObjKind, text: string, type?: string) => {
    if (!text.trim()) throw new ApiError("Text is required", 422);
    // A look-alike identical to an example of the same type would make the test contradict itself.
    if (kind === "negative" && type && items.some((x) => x.type === type && x.kind === "example" && x.text.trim().toLowerCase() === text.trim().toLowerCase())) {
      throw new ApiError("Already an example of this objection, so it cannot also be a look-alike.", 422);
    }
    if (SPOKEN.includes(kind) && CLAIM.test(text)) {
      throw new ApiError("Mentions a price, saving, discount or subsidy figure. The bot may not say those.", 422);
    }
  };
  const find = (id: string) => {
    const i = items.findIndex((x) => x.id === id);
    if (i < 0) throw new ApiError("Not found", 404);
    return i;
  };
  function reset() {
    n = 0;
    last = null;
    decisions = new Map();
    runs = [
      { id: "run_2", call_id: "nat1", lead_name: "Pankaj Sharma", at: "2026-11-26T15:10:00+05:30", suggestions: 1, status: "ok", cost_inr: 0.06 },
      { id: "run_1", call_id: "demo2", lead_name: "Asha", at: "2026-11-26T13:40:00+05:30", suggestions: 0, status: "ok", cost_inr: 0.04 },
    ];
    items = opts.empty ? [] : SEED.map(([t, k, text, st], i) => ({
      ...make(t, k, text, st as ObjEntry["status"], st === "suggested" ? "ai" : "ashwin", i === 6 ? ["lead_qualification"] : ["all"]),
      source: (st === "suggested" ? "ai" : i % 5 === 0 ? "console" : "seed") as ObjEntry["source"],
      updated_at: new Date(Date.UTC(2026, 10, 20 + (i % 6), 9, i)).toISOString(),
    }));
    if (!opts.empty) {
      QA.forEach(([t, k, text, defer]) => items.push({ ...make(t, k, text, "approved", "ashwin"), source: "seed", ...(defer ? { defer: true } : {}) }));
      // decisions made earlier: two approved (one inside the 24 h undo window, one outside) and a rejected one
      const hoursAgo = (h: number) => new Date(Date.now() - h * 3600_000).toISOString();
      const past: [string, ObjKind, string, "approved" | "rejected", number, string][] = [
        ["price", "example", "paisa kam hai abhi", "approved", 3, "ashwin"],
        ["monsoon", "negative", "barish kab aati hai yahan", "approved", 30, "ashwin"],
        ["trust", "example", "company ka koi office hai kya", "rejected", 5, "ashwin"],
      ];
      past.forEach(([t, k, text, d, h, by]) => {
        const e = { ...make(t, k, text, d, "ai"), source: "ai" as const, reason: "Reviewed earlier." };
        items.push(e);
        decisions.set(e.id, { decision: d, by, at: hoursAgo(h) });
      });
      FROM_HUMAN.forEach((c, i) => items.push({
        ...make(c.type, c.kind, c.text, "suggested", "ai"), source: "human_call" as const, reason: c.reason, call_id: "hc-demo1", turn_index: c.turn_index,
        finding: c.finding, detected: c.detected, updated_at: new Date(Date.UTC(2026, 10, 26, 8 + i, 20)).toISOString(),
      }));
      FROM_CALLS.forEach((c, i) => items.push({
        ...make(c.type, c.kind, c.text, "suggested", "ai"), source: "real_call", reason: c.reason, call_id: c.call_id, turn_index: c.turn_index,
        finding: c.finding, detected: c.detected, ...(c.effect ? { effect: c.effect } : {}),
        updated_at: new Date(Date.UTC(2026, 10, 26, 10 + i, 5)).toISOString(),
      }));
    }
  }
  let runs: LearningRun[] = [];
  // who decided what and when, for the Reviewed list (id -> decision)
  let decisions = new Map<string, { decision: "approved" | "rejected"; by: string; at: string }>();
  reset();

  return {
    isMock: true,
    reset,
    async list(o?: { call_id?: string }): Promise<Library> {
      await wait();
      const visible = items.filter((x) => x.status !== "rejected" && (!o?.call_id || x.call_id === o.call_id));
      return {
        types: TYPES, flows: FLOWS, items: visible.map((x) => ({ ...x })),
        groups: { objections: TYPES.slice(0, 9), intents: INTENTS, questions: TYPES.filter((t) => !TYPES.slice(0, 9).includes(t) && !INTENTS.includes(t)) },
      };
    },
    async create(b: NewEntry) {
      await wait();
      check(b.kind, b.text, b.type);
      const e = { ...make(b.type, b.kind, b.text.trim(), b.status ?? "approved", "console", b.flows?.length ? b.flows : ["all"]), source: "console" as const, ...convert(b.kind, b.text) };
      items.push(e);
      return { ...e };
    },
    async update(id: string, p: EntryPatch) {
      await wait();
      const i = find(id);
      if (p.type !== undefined && !TYPES.includes(p.type)) throw new ApiError("Unknown type", 422);
      if (p.text !== undefined) check(items[i].kind, p.text, p.type ?? items[i].type);
      // Moving it onto a meaning that already exists closes this suggestion as a duplicate instead of failing.
      if (p.type !== undefined || p.kind !== undefined) {
        const t = p.type ?? items[i].type, k = p.kind ?? items[i].kind, norm = (x: string) => x.trim().toLowerCase();
        const twin = items.find((x, j) => j !== i && x.type === t && x.kind === k && x.status === "approved" && norm(x.text) === norm(items[i].text));
        if (twin) {
          items[i] = { ...items[i], status: "rejected", merged_into: twin.id, reason: `Already known as ${t}`, updated_at: nowIso() };
          decisions.set(items[i].id, { decision: "rejected", by: "ashwin", at: nowIso() });
          return { ...items[i] };
        }
      }
      const wasSuggested = items[i].status === "suggested";
      items[i] = { ...items[i], ...(p.type !== undefined ? { type: p.type } : {}), ...(p.kind !== undefined ? { kind: p.kind } : {}), ...(p.text !== undefined ? { original_text: null, ...convert(p.kind ?? items[i].kind, p.text) } : {}), ...(p.flows ? { flows: p.flows.length ? p.flows : ["all"] } : {}), ...(p.status ? { status: p.status } : {}), updated_at: nowIso() };
      const st = items[i].status;
      if (wasSuggested && (st === "approved" || st === "rejected")) decisions.set(items[i].id, { decision: st, by: "ashwin", at: nowIso() });
      if (st === "suggested") decisions.delete(items[i].id); // undone
      return { ...items[i] };
    },
    async remove(id: string) { await wait(); items.splice(find(id), 1); },
    async estimateSuggest(r: SuggestRequest) { await wait(); return { estimate_inr: Math.round((0.06 + 0.02 * r.n) * 100) / 100 }; },
    async suggest(r: SuggestRequest) {
      await wait();
      const have = new Set(items.filter((x) => x.type === r.type && x.kind === r.kind).map((x) => x.text));
      const fresh = POOL[r.kind].filter((t) => !have.has(t)).slice(0, r.n);
      const made = fresh.map((t) => make(r.type, r.kind, t, "suggested", "ai"));
      items.push(...made);
      return { items: made.map((x) => ({ ...x })), cost_inr: Math.round((0.06 + 0.02 * r.n) * 100) / 100, rejected: Math.max(0, r.n - fresh.length) };
    },
    async context(id: string): Promise<EntryContext | null> {
      await wait();
      const e = items[find(id)];
      const c = FROM_CALLS.find((x) => x.call_id === e.call_id && x.turn_index === e.turn_index);
      if (!c || e.call_id == null) return null;
      return {
        call_id: c.call_id, turn_index: c.turn_index, lead_name: "Pankaj", started_at: 1764140000,
        before: { speaker: "bot", text: c.before }, line: { speaker: "customer", text: c.text },
        after: { speaker: "bot", text: "Achha. Aapka mahine ka bijli bill kitna aata hai?" },
      };
    },
    async stats(): Promise<VariantStat[]> {
      await wait();
      // deterministic numbers per rebuttal/reassure entry: some well used, one weak, some barely used
      const spoken = items.filter((x) => (x.kind === "rebuttal" || x.kind === "reassure") && x.status === "approved");
      return spoken.map((x, i) => {
        const shown = [42, 28, 6, 15, 0, 33][i % 6];
        const recovered = Math.round(shown * [0.74, 0.43, 0.5, 0.66, 0, 0.58][i % 6]);
        return { id: x.id, shown, recovered, booked: Math.round(recovered * [0.4, 0.2, 0.3, 0.35, 0, 0.3][i % 6]) };
      });
    },
    async search(q: string, k = 20): Promise<SearchHit[]> {
      await wait();
      const words = q.toLowerCase().split(/\s+/).filter((w) => w.length >= 2);
      if (!words.length) return [];
      const grams = (t: string) => new Set(Array.from({ length: Math.max(0, t.length - 2) }, (_, i) => t.slice(i, i + 3)));
      const qg = grams(q.toLowerCase());
      return items
        .map((entry) => {
          const t = entry.text.toLowerCase();
          const word = words.filter((w) => t.includes(w)).length / words.length;
          const tg = grams(t);
          const shared = [...qg].filter((g) => tg.has(g)).length;
          const sim = qg.size && tg.size ? shared / Math.sqrt(qg.size * tg.size) : 0;
          return { entry: { ...entry }, score: Math.min(1, 0.65 * word + 0.8 * sim) };
        })
        .filter((h) => h.score > 0.12)
        .sort((a, b) => b.score - a.score)
        .slice(0, k);
    },
    async estimateAnalyze() { await wait(); return { estimate_inr: 0.06 }; },
    async analyze(callId: string): Promise<AnalyzeResult> {
      await wait();
      const made = FROM_CALLS.slice(0, 2).map((c) => ({ ...make(c.type, c.kind, c.text + " ", "suggested", "ai"), source: "real_call" as const, reason: c.reason, call_id: callId, turn_index: c.turn_index, finding: c.finding, detected: c.detected }));
      items.push(...made);
      runs = [{ id: `run_${runs.length + 3}`, call_id: callId, lead_name: "Pankaj", at: nowIso(), suggestions: made.length, status: "ok", cost_inr: 0.06 }, ...runs];
      return { call_id: callId, analyzed_turns: 12, suggestions: made.map((x) => ({ ...x })), cost_inr: 0.06 };
    },
    async callLearning(callId: string): Promise<CallLearning | null> {
      await wait();
      if (!["demo1", "nat1"].includes(callId)) return null; // calls the mock knows nothing about
      return {
        instances: [
          { turn_index: 3, kind: "objection", detected: "price", rebuttal_id: items.find((i) => i.kind === "rebuttal" && i.type === "price")?.id ?? null, rebuttal_text: "Samajh sakti hoon. Pehle visit par expert aapko poori detail bata denge, koi charge nahi.", outcome: "recovered" },
          { turn_index: 7, kind: "question", detected: "warranty_general", rebuttal_id: null, rebuttal_text: null, outcome: null },
          { turn_index: 9, kind: "objection", detected: "think_later", rebuttal_id: null, rebuttal_text: "Koi baat nahi, aap araam se soch lijiye. Visit free hai.", outcome: "booked" },
        ],
        review: { model: "sarvam-105b", cost_inr: 0.06, at: "2026-11-26T15:10:00+05:30", status: "ok" },
      };
    },
    async reviewed(): Promise<ReviewedItem[]> {
      await wait();
      return [...decisions.entries()]
        .flatMap(([id, d]) => { const e = items.find((x) => x.id === id); return e ? [{ ...e, decision: d.decision, reviewed_by: d.by, reviewed_at: d.at }] : []; })
        .sort((a, b) => b.reviewed_at.localeCompare(a.reviewed_at));
    },
    async runs() { await wait(); return runs.map((r) => ({ ...r })); },
    async estimateEval() { await wait(); return { estimate_inr: 3.2 }; },
    async runEval() { await wait(); last = { ...EVAL, ran_at: nowIso() }; return last; },
    async lastEval() { await wait(); return last ?? (opts.empty ? null : EVAL); },
  };
}
