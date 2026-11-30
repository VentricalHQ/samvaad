// The Models page's data: platform-97's /api/models (the intent-classifier registry). Any field can be null on older records.
export type Bench = { accuracy: number | null; macro_f1: number | null; n: number | null; hash?: string | null; by_language?: Record<string, { n?: number; accuracy?: number | null }> | null };
export type Languages = {
  supported?: string[]; partial?: string[]; unsupported?: string[]; names?: Record<string, string>; notes?: string;
  training_rows?: Record<string, number> | null; training_note?: string;
};
// What changed in a release, or what an experiment tested. Every part can be missing: render a dash.
export type MetricChange = { label?: string | null; metric?: string | null; from?: number | null; to?: number | null; delta?: number | null; text?: string | null };
export type Changelog = {
  summary?: string | null;
  parent?: string | null;
  data?: { added?: number | null; removed?: number | null; by_source?: Record<string, { added?: number; removed?: number; kept?: number }> | null; note?: string | null } | null;
  features?: string[] | null;
  labels?: { added?: string[] | null; removed?: string[] | null } | null;
  fixes?: string[] | null;
  metrics?: Record<string, MetricChange> | null;
  notes?: string | null;
  unknowns?: string[] | null;
  components_changed?: { family?: string | null; family_name?: string | null; from?: string | null; to?: string | null; summary?: string | null }[] | null; // a bundle: what changed in each component
  // experiments
  hypothesis?: string | null;
  variant?: string | null;
  result?: { baseline?: string | null; metrics?: Record<string, MetricChange> | null; text?: string | null } | null;
  verdict?: "kept" | "discarded" | "promoted" | "pending" | string | null;
};
export type BundleComponent = { family: string; family_name?: string | null; version: string; status?: string | null; model?: ModelSummary };

export type ModelSummary = {
  origin?: string | null; // trained | backfilled (was `status` on older servers)
  display?: string | null; // "Samvaad Samjho 2.0.0 · stable · current"
  family_name?: string | null;
  components?: BundleComponent[] | null; // a bundle's intent and chooser
  changelog?: Changelog | null;
  version: string;
  family?: string; // intent | reply-chooser; absent on an older server
  display_name?: string | null;
  kind: "release" | "experiment";
  aliases: string[];
  is_current: boolean;
  created_at: string | null;
  released_at: string | null;
  status: string | null; // trained | backfilled
  bump: "initial" | "major" | "minor" | "patch" | null;
  bump_reason: string | null;
  note: string | null;
  parent: string | null;
  promoted_from: string | null;
  released_as: string | null;
  git_commit: string | null;
  groups: string[];
  classes: number | null;
  // Real records vary: sources can be a note ("UNKNOWN: ...") instead of a list, corpus a flag or a name, corpus_policy an object.
  data: { total_rows: number | null; hash: string | null; description: string | null; corpus: unknown; sources: { name: string; rows: number | null }[] | string | null; corpus_policy: unknown };
  languages?: Languages | null;
  benchmarks: Record<string, Bench>;
  latency: { p50_ms: number | null; p95_ms: number | null };
};
export type Family = { family: string; models: number; current: string | null; display_name?: string | null };
export type ModelList = {
  view?: "bundles" | "components";
  family?: string; current: string | null; source: "database" | "file"; experiments_hidden: number; models: ModelSummary[] };

export type PerClass = Record<string, { precision: number | null; recall: number | null; f1: number | null; support: number | null }>;
export type ModelDetail = ModelSummary & { source: string; record: { benchmarks?: Record<string, Bench & { per_class?: PerClass }> } & Record<string, unknown> };

export type BenchCompare = {
  comparable: boolean;
  reason?: string;
  n?: [number | null, number | null];
  a?: { accuracy: number | null; macro_f1: number | null };
  b?: { accuracy: number | null; macro_f1: number | null };
  delta?: { accuracy: number; macro_f1: number };
  per_class_f1_delta?: Record<string, number>;
};
export type Compare = {
  a: ModelSummary;
  b: ModelSummary;
  benchmarks: Record<string, BenchCompare>;
  data_diff: Record<string, { added?: unknown; removed?: unknown; kept?: unknown }> | null;
  data_diff_note: string | null;
  latency: { a: { p50_ms?: number | null; p95_ms?: number | null }; b: { p50_ms?: number | null; p95_ms?: number | null } } | null;
};

// How often Samvaad, running on live calls, agreed with the bot: its intent reading against the controller's, its reply chooser against the line the bot picked.
export type Agreement = { n: number; agree: number; pct: number | null; guessing?: number };
export type LiveAgreement = { version: string; calls: number | null; intent: Agreement | null; chooser: Agreement | null };

export type ModelsApi = {
  isMock: boolean;
  list: (o: { all?: boolean; family?: string; view?: "bundles" | "components" }) => Promise<ModelList>;
  families: () => Promise<Family[]>;
  detail: (v: string, o?: { family?: string; view?: "bundles" | "components" }) => Promise<ModelDetail>;
  compare: (a: string, b: string, family?: string) => Promise<Compare>;
  liveAgreement: () => Promise<LiveAgreement[] | null>; // null: the server does not offer it (yet)
};
