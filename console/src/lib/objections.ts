// Shapes of the Objections API (agreed with Track A). `flows: ["all"]` means every call flow.
export type ObjKind = "example" | "negative" | "rebuttal" | "reassure";
export type ObjStatus = "approved" | "suggested";
export type ObjSource = "seed" | "console" | "ai" | "real_call" | "human_call";

export type ObjEntry = {
  id: string;
  type: string;
  flows: string[];
  kind: ObjKind;
  text: string;
  status: ObjStatus | "rejected"; // a PATCH to "rejected" answers with the entry once, then it is left out of every list
  created_by: string;
  updated_at: string; // ISO-8601
  source?: ObjSource; // where it came from; older servers only send created_by
  reason?: string | null; // the AI review's reason for a suggestion; "Not converted: ..." when the Hindi conversion failed
  merged_into?: string | null; // a PATCH that moved the entry onto one that already exists: this suggestion was rejected as a duplicate of that id
  original_text?: string | null; // what was typed, only when the server converted it to the bot's Hindi style (`text`)
  call_id?: string | null; // real_call: the call that produced it
  turn_index?: number | null; // real_call: the customer turn that triggered it
  defer?: boolean; // Q&A answer that defers to the expert visit instead of answering
  detected?: string | null; // suggestions from a call: what the bot took the remark for (a type, a question id, or nothing)
  finding?: "missed" | "mislabeled" | "false_alarm" | "unanswered_question" | null;
  effect?: string | null; // one plain-English sentence on what approving does
  script?: number | string | null; // a reply tied to one script major version (2 = script 2.x), as a number or text; none: untagged
};

export type TypeGroups = { objections: string[]; intents: string[]; questions: string[] };
export type Library = {
  types: string[];
  flows: string[];
  items: ObjEntry[];
  groups?: TypeGroups; // newer servers say which group each type belongs to
  labels?: Record<string, string>; // ... and what to call it
};

export type NewEntry = { type: string; kind: ObjKind; text: string; flows?: string[]; status?: "suggested" }; // suggested: wait for approval
export type EntryPatch = { text?: string; flows?: string[]; type?: string; kind?: ObjKind; status?: "approved" | "rejected" | "suggested" };
export type SuggestRequest = { type: string; kind: ObjKind; n: number };
export type SuggestResult = { items: ObjEntry[]; cost_inr: number; rejected?: number };

export type EvalResult = {
  ran_at: string;
  cost_inr: number;
  cases: number;
  per_type: { type: string; n: number; tp: number; fp: number; fn: number; precision: number | null; recall: number | null }[]; // null: no cases to measure
  hard_negatives: { total: number; false_alarms: { text: string; taken_for: string }[] };
  confusion: { expected: string; taken_for: string; count: number; examples: string[] }[];
};

export type ContextLine = { speaker: "bot" | "customer"; text: string };
export type EntryContext = {
  call_id: string;
  turn_index: number;
  lead_name: string | null;
  started_at: number | null;
  before: ContextLine | null;
  line: ContextLine;
  after: ContextLine | null;
};
export type VariantStat = { id: string; shown: number; recovered: number; booked: number };
export type SearchHit = { entry: ObjEntry; score: number; highlights?: [number, number][] };
export type LearningRun = {
  id: string;
  call_id: string;
  lead_name: string | null;
  at: string;
  suggestions: number;
  status: "ok" | "error";
  cost_inr: number;
  error?: string;
};
export type CallInstance = {
  turn_index: number;
  kind: "objection" | "question";
  detected: string;
  rebuttal_id: string | null;
  rebuttal_text: string | null;
  outcome: "recovered" | "lost" | "booked" | null;
};
export type CallReview = { model: string; cost_inr: number; at: string; status: "ok" | "error" };
export type CallLearning = { instances: CallInstance[]; review: CallReview | null };

// A suggestion someone has already decided on (Review, Reviewed tab).
export type ReviewedItem = ObjEntry & { decision: "approved" | "rejected"; reviewed_by: string | null; reviewed_at: string };

export type AnalyzeResult = { call_id: string; analyzed_turns: number; suggestions: ObjEntry[]; cost_inr: number };

export interface ObjectionsApi {
  readonly isMock: boolean;
  list(opts?: { call_id?: string }): Promise<Library>; // call_id: only what came from that call
  create(body: NewEntry): Promise<ObjEntry>;
  update(id: string, patch: EntryPatch): Promise<ObjEntry>;
  remove(id: string): Promise<void>;
  estimateSuggest(req: SuggestRequest): Promise<{ estimate_inr: number }>;
  suggest(req: SuggestRequest): Promise<SuggestResult>;
  estimateEval(): Promise<{ estimate_inr: number }>;
  runEval(): Promise<EvalResult>;
  lastEval(): Promise<EvalResult | null>;
  context(id: string): Promise<EntryContext | null>; // null: this entry has no call behind it
  stats(): Promise<VariantStat[]>;
  search(q: string, k?: number): Promise<SearchHit[]>;
  estimateAnalyze(callId: string): Promise<{ estimate_inr: number }>;
  analyze(callId: string): Promise<AnalyzeResult>;
  runs(): Promise<LearningRun[]>;
  callLearning(callId: string): Promise<CallLearning | null>; // null: the server has no per-call learning yet
  reviewed(): Promise<ReviewedItem[]>; // decided suggestions, newest first
}
