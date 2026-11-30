import { req, send } from "./api";

// Customer questions the bot noted for the expert after a call. A person turns each into a Q&A topic: Track A's /api/new-questions.
export type NewQuestionStatus = "suggested" | "approved" | "rejected";
export type NewQuestion = {
  id: string;
  status: NewQuestionStatus;
  question: string; // the customer's words, masked for names and numbers
  context: { before: string | null; line: string | null };
  call_id: string | null;
  turn_index: number | null;
  topic: string;
  draft_answer: string | null; // written from the fact sheet only; null when the facts do not cover it
  draft_note: string | null;
  reason: string | null;
  updated_at: string | number | null;
};
export type Approval = { topic: string; answer: string; defer: boolean; script: number | null };

// An existing topic id or a new snake_case one, 2 to 40 characters.
export const TOPIC_RE = /^[a-z][a-z0-9_]{1,39}$/;
export const validTopic = (t: string) => TOPIC_RE.test(t);

const id = (x: string) => encodeURIComponent(x);

export const newQuestionsApi = {
  list: async (status: NewQuestionStatus) => (await req<{ items: NewQuestion[] }>(`/new-questions?status=${status}`)).items,
  // Errors carry the server's reason (422 claim_check / invalid), 409 for one already decided, 404 for an unknown id.
  approve: (qid: string, a: Approval) => send("POST", `/new-questions/${id(qid)}/approve`, a),
  reject: (qid: string) => send("POST", `/new-questions/${id(qid)}/reject`) as Promise<NewQuestion>,
};
