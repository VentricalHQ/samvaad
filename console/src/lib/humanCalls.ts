// The human-call upload API (/api/human-calls): upload a human tele-caller's recording and learn from it.
export type HcStatus = "queued" | "transcribing" | "analysing" | "done" | "failed";
export type HcOutcome = "meeting_booked" | "callback" | "not_interested" | "no_decision" | "other" | "unclear";
export type HcVerdict = "human_better" | "bot_better" | "similar";

export type HcItem = {
  id: string;
  filename: string;
  status: HcStatus;
  created_at: string; // ISO-8601
  duration_s: number | null;
  estimate_inr: number | null;
  cost_inr: number | null;
  suggestions: number; // library entries still tied to this call
  outcome: HcOutcome | null;
  error: string | null;
};

export type HcTurn = { speaker: "agent" | "customer"; text: string; start_s: number };
export type HcObjection = { turn_index: number; customer_text: string; type: string; agent_response_text: string; outcome_after: "recovered" | "lost" };
export type HcQuestion = { turn_index: number; text: string; topic: string; agent_answer_text: string };
export type HcComparison = { turn_index: number; kind: "objection" | "question"; type: string; human_line: string; bot_line: string; verdict: HcVerdict };
export type HcAnalysis = {
  flow: string[];
  objections: HcObjection[];
  questions: HcQuestion[];
  rapport_phrases: string[];
  outcome: HcOutcome;
  bot_comparison: HcComparison[];
};
export type HcRecord = {
  id: string;
  filename: string;
  status: HcStatus;
  created_at: string;
  duration_s: number | null;
  estimate_inr: number | null;
  error: string | null;
  turns: HcTurn[] | null;
  cost: { stt_inr: number; analysis_inr: number; total_inr: number } | null;
  suggestions: { id: string; type: string; kind: string; text: string; turn_index: number }[] | null;
  dropped: { turn_index: number; type: string; kind: string; text: string; why: string }[] | null;
  analysis: HcAnalysis | null;
};

export type HcEstimate = { duration_s: number; estimate_inr: number };

export interface HumanCallsApi {
  readonly isMock: boolean;
  estimate(file: File): Promise<HcEstimate>; // a dry run: nothing is stored or spent
  upload(file: File): Promise<HcRecord>; // queued; the job runs in the background
  list(): Promise<HcItem[]>;
  get(id: string): Promise<HcRecord>;
  remove(id: string): Promise<void>;
  audioUrl(id: string): string;
}
