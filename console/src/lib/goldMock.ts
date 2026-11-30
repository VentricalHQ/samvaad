import type { GoldApi, GoldCandidate, GoldProgress } from "./gold";

// A fake gold set with the server's rules (a label must be one of the known ones; null clears; progress counts agreement with the AI).
const LABELS = ["already_installed", "annoyance", "answer", "ask_family", "busy", "callback", "competitor", "complaint", "confused", "dnc", "dont_know", "feedback", "hold", "hurry", "issue", "language", "maintenance", "monsoon", "not_interested", "other", "price", "question", "repeat", "roof_safety", "think_later", "trust", "wrong_number", "wrong_person"];

const ROWS: [string, string, string, string][] = [
  ["haan boliye, kya baat hai?", "Namaste, kya main Pankaj ji se baat kar rahi hoon?", "", "answer"],
  ["abhi busy hoon, shaam ko call karna", "Kya aapke paas do minute hain?", "haan", "callback"],
  ["bill toh teen hazaar aata hai", "Aapka mahine ka bijli bill kitna aata hai?", "haan", "answer"],
  ["panel ki warranty kitni milti hai?", "Aapki chhat kitne square feet ki hogi?", "lagbhag 500", "question"],
  ["bahut mehenga hota hai yeh toh", "Expert visit mein poori detail mil jayegi.", "achha", "price"],
  ["beta se puchna padega", "Kya aap visit ke liye kal subah ya shaam rakhna chahenge?", "hmm", "ask_family"],
  ["barish mein kaam karega kya?", "Panel dhoop se bijli banate hain.", "achha", "monsoon"],
  ["mujhe interest nahi hai", "Kya aapko solar ke baare mein jaankari chahiye?", "haan", "not_interested"],
  ["hello? awaaz nahi aa rahi", "Aap solar ke liye interested the, sahi?", "", "repeat"],
  ["dopahar wala theek rahega", "Kal ke liye teen slot hain: subah, dopahar ya shaam.", "achha", "answer"],
  ["Tata Power se baat chal rahi hai", "Kya aapne pehle kisi se baat ki hai?", "nahi", "competitor"],
  ["chhat kamzor hai, bojh utha payegi?", "Aapki chhat kis cheez ki bani hai?", "cement", "roof_safety"],
  ["ek minute ruko, main aata hoon", "Main aapko do minute mein sab samjha deti hoon.", "", "hold"],
  ["jaldi bolo, mere paas time nahi hai", "Main Pari, SolarSquare se bol rahi hoon.", "", "hurry"],
  ["yeh sab kyun puch rahe ho?", "Aapka meter government wala hai?", "haan", "annoyance"],
  ["maintenance kaun karega baad mein?", "Installation ke baad service hamari hogi.", "achha", "maintenance"],
  ["pehle se lagwa liya hai", "Kya aapke ghar mein solar laga hai?", "", "already_installed"],
  ["sochkar bataunga", "Visit free hai, koi commitment nahi.", "hmm", "think_later"],
  ["kya yeh company bharosemand hai?", "Hum 2015 se solar laga rahe hain.", "achha", "trust"],
  ["galat number hai yeh", "Kya main Pankaj ji se baat kar rahi hoon?", "", "wrong_number"],
];

export function createGoldMock(delayMs = 0): GoldApi {
  const rows: GoldCandidate[] = Array.from({ length: 40 }, (_, i) => {
    const [text, prev, prev_customer, llm] = ROWS[i % ROWS.length];
    // a few the AI got wrong, so confirming is not always a rubber stamp
    const llm_label = i % 7 === 3 ? "other" : llm;
    return { id: `g${String(i + 1).padStart(3, "0")}`, text: i < ROWS.length ? text : `${text} (${Math.floor(i / ROWS.length) + 1})`, prev, prev_customer: prev_customer || null, llm_label, label: null };
  });
  const wait = <T,>(x: T) => new Promise<T>((r) => setTimeout(() => r(JSON.parse(JSON.stringify(x))), delayMs));
  const progress = (): GoldProgress => {
    const done = rows.filter((r) => r.label);
    const by_label: Record<string, number> = {};
    for (const r of done) by_label[r.label!] = (by_label[r.label!] ?? 0) + 1;
    return { candidates: rows.length, confirmed: done.length, remaining: rows.length - done.length, target: 30, active: done.length >= 30, by_label, agree_with_llm_pct: done.length ? Math.round((done.filter((r) => r.label === r.llm_label).length / done.length) * 100) : null };
  };
  return {
    isMock: true,
    list: () => wait({ total: rows.length, offset: 0, labels: LABELS, candidates: rows }),
    progress: () => wait(progress()),
    confirm: async (id, label) => {
      const r = rows.find((x) => x.id === id);
      if (!r) throw Object.assign(new Error(`no such candidate: ${id}`), { status: 404 });
      if (label !== null && !LABELS.includes(label)) throw Object.assign(new Error(`unknown label: ${label}`), { status: 422 });
      r.label = label;
      return wait(progress());
    },
  };
}
