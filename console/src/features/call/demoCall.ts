import type { ServerEvent, Turn } from "@/lib/types";

// A made-up call in progress, for reviewing the Call page's design without a phone line: open the page with ?mock=1&demo=1.
const t = (index: number, speaker: "bot" | "customer", text: string, more: Partial<Turn> = {}): ServerEvent => ({
  type: "turn",
  data: { index, speaker, text, at: 1796000000 + index * 6, sentiment: null, interrupted: false, latency_ms: null, line_id: null, ...more },
});

export const DEMO_EVENTS: ServerEvent[] = [
  { type: "call.started", data: { call_id: "demo1", lead_name: "Pankaj Verma", mode: "script" } },
  { type: "stage", data: { stage: "opening", status: "passed" } },
  { type: "stage", data: { stage: "interest", status: "passed" } },
  { type: "stage", data: { stage: "pitch", status: "passed" } },
  { type: "stage", data: { stage: "bill", status: "passed" } },
  t(0, "bot", "Namaste, kya main Pankaj ji se baat kar rahi hoon?", { latency_ms: 640, line_id: "greet_identity" }),
  t(1, "customer", "haan boliye", { sentiment: "neutral", intent: "answer", shadow: { label: "answer", confidence: 0.97, ms: 4, model_version: "2.0.0" } }),
  t(2, "bot", "Main Pari, SolarSquare se. Aapne solar ke baare mein poochha tha. Kya do minute baat kar sakte hain?", { latency_ms: 710 }),
  t(3, "customer", "haan, par bill toh bahut aata hai, teen hazaar ke aas paas", { sentiment: "positive", intent: "answer", shadow: { label: "answer", confidence: 0.91, ms: 5, model_version: "2.0.0" } }),
  t(4, "bot", "Achha, teen hazaar ke aas paas. Kya aapke ghar mein government meter laga hai?", { latency_ms: 590 }),
  t(5, "customer", "meter laga hai par beta ke naam pe hai, aur yeh sab mehenga hoga na?", { sentiment: "neutral", intent: "objection", detected: "price", shadow: { label: "price", confidence: 0.84, ms: 5, model_version: "2.0.0" } }),
  t(6, "bot", "Samajh sakti hoon. Expert visit mein poori detail mil jayegi, aur visit bilkul free hai.", { latency_ms: 820 }),
  { type: "stage", data: { stage: "meter", status: "passed" } },
  { type: "fields", data: { fields: { bill_amount: 3000, meter_status: "family", city: "Pune" }, flags: [] } },
  { type: "sentiment", data: { sentiment: "neutral" } },
  { type: "partial", data: { text: "haan theek hai, chhat ke baare mein" } },
];
