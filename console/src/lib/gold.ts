// The gold labelling screen's data: Track B's /api/gold. Candidates hold masked corpus text.
export type GoldCandidate = {
  id: string;
  text: string; // the customer line to label
  prev: string | null; // the agent's line just before it
  prev_customer: string | null; // the customer's turn before that
  llm_label: string | null; // what the AI guessed
  label: string | null; // what the reviewer confirmed (null: not yet)
};
export type GoldList = { total: number; offset?: number; labels: string[]; candidates: GoldCandidate[] };
export type GoldProgress = { candidates: number; confirmed: number; remaining: number; target: number; active: boolean; by_label: Record<string, number>; agree_with_llm_pct: number | null };

export type GoldApi = {
  isMock: boolean;
  list: () => Promise<GoldList>;
  progress: () => Promise<GoldProgress>;
  confirm: (id: string, label: string | null) => Promise<GoldProgress>; // null clears it
};
