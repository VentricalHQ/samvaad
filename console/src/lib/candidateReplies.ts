import { req, send } from "./api";

// Replies the writer wrote that a person can turn into approved library replies: Track A's /api/candidate-replies.
export type CandidateStatus = "pending" | "approved" | "rejected";
export type CandidateReply = {
  id: string;
  call_id: string | null;
  turn_index: number | null;
  persona: string | null;
  label: string | null; // the customer's moment type
  customer_text: string; // masked for names and numbers
  reply_text: string; // what the writer said (the edited text once a person has changed it)
  original_text?: string | null; // the writer's own text, kept when a person edited it
  writer: "likho" | "sarvam" | string;
  pending_question: string | null;
  status: CandidateStatus;
  created_at: string | null;
  decided_by: string | null;
  decided_at: string | null;
  reason?: string | null; // why it was rejected, when a reason was given
  audio_url: string | null; // set once the approved line has been recorded
};

export const writerName = (w: string) => (w === "likho" ? "Samvaad Likho" : w === "sarvam" ? "Sarvam" : w);

const id = (x: string) => encodeURIComponent(x);

export const candidateRepliesApi = {
  list: (status: CandidateStatus) => req<CandidateReply[]>(`/candidate-replies?status=${status}&limit=50`),
  // 404 unknown id, 409 already decided, 422 bad body: each carries the server's reason.
  // reply_text replaces the reply and is checked like new questions (claims, gender, length): a 422 carries the reasons.
  approve: (cid: string, by: string, reply_text?: string) => send("POST", `/candidate-replies/${id(cid)}/approve`, { by, ...(reply_text ? { reply_text } : {}) }) as Promise<CandidateReply>,
  reject: (cid: string, by: string, reason?: string) => send("POST", `/candidate-replies/${id(cid)}/reject`, { by, ...(reason ? { reason } : {}) }) as Promise<CandidateReply>,
};
