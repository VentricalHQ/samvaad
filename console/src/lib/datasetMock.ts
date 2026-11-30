import type { CallFilters, DatasetApi, DatasetCall, DatasetCallDetail, DatasetSummary, Pipeline, Quality } from "./dataset";

const KINDS = ["sales_call", "follow_up", "support", "wrong_number"];
const SOURCES = ["bot", "human", "import"];
const LANGS = ["hi-Latn", "hi", "hi-en", "en"];
const QUALITY: Quality[] = ["good", "good", "average", "good", "bad", "average"];
const CUSTOMER = ["answer", "other", "question", "price", "think_later", "hurry", "repeat", "not_interested"];
const AGENT = ["greet", "ask", "ack", "pitch", "answer_question", "rebut", "book", "close"];
const LINES: [string, string][] = [
  ["Namaste, kya main [NAME] ji se baat kar rahi hoon?", "haan boliye"],
  ["Aapka mahine ka bijli bill kitna aata hai?", "teen hazaar ke aas paas"],
  ["Kya aapke ghar mein government meter laga hai?", "haan laga hai"],
  ["Aapki chhat kitne square feet ki hogi?", "pata nahi, bahut mehenga lagta hai yeh sab"],
  ["Expert visit mein poori detail mil jayegi, bilkul free.", "sochkar bataunga"],
  ["Kal ke liye teen slot hain: subah, dopahar ya shaam.", "dopahar theek rahega"],
];

export function createDatasetMock(opts: { idle?: boolean; delayMs?: number } = {}): DatasetApi {
  const calls: DatasetCall[] = Array.from({ length: 64 }, (_, i) => ({
    id: `dc-${String(i + 1).padStart(4, "0")}`, source: SOURCES[i % 3], kind: KINDS[i % 4], quality: QUALITY[i % 6], labelled: i % 3 !== 0, labelled_turns: i % 3 !== 0 ? 6 + (i % 5) : 0, agent_tier: i % 4 === 0 ? "top" : null, turns: 8 + (i % 9),
    duration_s: 70 + ((i * 37) % 260), language: LANGS[i % 4], at: new Date(Date.parse("2026-11-26T10:00:00Z") - i * 3600e3 * 5).toISOString(),
  }));
  const wait = <T,>(x: T) => new Promise<T>((r) => setTimeout(() => r(JSON.parse(JSON.stringify(x))), opts.delayMs ?? 0));
  const total = 300, failed = 3;
  let done = opts.idle ? total - failed : 120; // the fake run advances a little on every poll; an idle one has finished
  const summary: DatasetSummary = {
    calls: 1204, training_calls: 746, turns: 38420, labelled_pct: 0.62, labelled_turns: 23820, labelled_total: 38420, by_label_kind: { answer: 8100, agent_act: 11580, objection: 2400, question: 1810, intent: 1300, other: 3930 },
    by_quality: { good: 701, average: 349, bad: 128, unrated: 26 },
    by_kind: { sales_call: 812, follow_up: 233, support: 118, wrong_number: 41 }, by_source: { bot: 640, human: 430, import: 134 }, languages: { hi: 2960, mr: 1210, "mixed-mr": 640, "hi-Latn": 5210 },
    labels: { customer_intent: { "answer:bill": 2100, other: 3930, "question:net_metering": 810, "objection:price": 640, "objection:think_later": 410, "intent:hurry": 322, "intent:repeat": 260, "objection:not_interested": 205 }, agent_act: { ask: 3900, echo_ack: 3100, pitch: 1500, greet: 600, "rebuttal:price": 640, book: 330, close: 300 } },
  };
  return {
    isMock: true,
    summary: () => wait(summary),
    calls: async (f: CallFilters, offset, limit) => {
      const rows = calls.filter((c) => (!f.source || c.source === f.source) && (!f.kind || c.kind === f.kind) && (!f.quality || c.quality === f.quality) && (!f.labelled || (f.labelled === "yes") === c.labelled));
      return wait({ total: rows.length, calls: rows.slice(offset, offset + limit) });
    },
    call: async (id) => {
      const c = calls.find((x) => x.id === id);
      if (!c) throw Object.assign(new Error(`no such call: ${id}`), { status: 404 });
      const turn_list = Array.from({ length: c.turns ?? 8 }, (_, i) => {
        const agent = i % 2 === 0, [a, b] = LINES[Math.floor(i / 2) % LINES.length];
        const cust = CUSTOMER[(i + c.id.length) % CUSTOMER.length];
        const labels = !c.labelled ? [] : agent ? [{ kind: "agent_act", label: AGENT[(i / 2) % AGENT.length], source: "llm", worked: null }] : [{ kind: cust === "price" || cust === "think_later" || cust === "not_interested" ? "objection" : cust === "question" ? "question" : "intent", label: cust, source: "llm", worked: i % 4 === 1 ? true : i % 6 === 3 ? false : null }];
        return { index: i, speaker: agent ? "agent" as const : "customer" as const, text: agent ? a : b, labels };
      });
      return wait<DatasetCallDetail>({ ...c, turn_list });
    },
    pipeline: async () => {
      if (!opts.idle && done < total) done = Math.min(total, done + 5 + Math.floor(Math.random() * 3));
      const left = total - done - failed;
      const p: Pipeline = {
        active: !opts.idle && done + failed < total, total, done, failed,
        stages: { queued: Math.max(0, left - 9), downloading: Math.min(3, left), transcribing: Math.min(4, Math.max(0, left - 3)), labelling: Math.min(2, Math.max(0, left - 7)), done },
        rate_per_min: opts.idle ? null : 34, eta_s: opts.idle ? null : Math.round((Math.max(0, left) / 34) * 60),
        run: "run-20261127-0412", batch: 3, batch_total: 5,
        transcribed: done + 12, labelling_pending: 12,
        batches: [
          { batch: "1", total: 60, queued: 0, transcribing: 0, transcribed: 60, labelled: 60, failed: 0, status: "done", eta_s: 0 },
          { batch: "2", total: 60, queued: 0, transcribing: 0, transcribed: 60, labelled: 58, failed: 1, status: "labelling", eta_s: 0 },
          { batch: "3", total: 60, queued: 21, transcribing: 4, transcribed: 35, labelled: 2, failed: 0, status: "transcribing", eta_s: 1500 },
          { batch: "4", total: 60, queued: 60, transcribing: 0, transcribed: 0, labelled: 0, failed: 0, status: "queued", eta_s: null },
          { batch: "5", total: 60, queued: 60, transcribing: 0, transcribed: 0, labelled: 0, failed: 0, status: "queued", eta_s: null },
        ],
      };
      return wait(p);
    },
  };
}
