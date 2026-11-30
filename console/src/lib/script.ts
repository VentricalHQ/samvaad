// The script page's data shapes: Track A's /api/script (see src/voice_agent/app/script.py).

export type Op = "set" | "add" | "remove";
export type Change = { line_id: string; mood: string; op?: Op; index?: number; text?: string; original_text?: string };

export type ScriptLine = {
  id: string;
  tone?: string;
  locked: boolean;
  placeholders: string[];
  describe?: string;
  variants: Record<string, string[]>; // mood -> texts (normal, empathetic, brisk, continue)
};
export type ScriptGroup = { stage: string; lines: ScriptLine[] };

export type VersionMeta = { version: string; parent: string | null; hash: string; note: string; author: string; created_at: string | number; is_live: boolean; bump_reason?: string; status?: string | null; can_make_live?: boolean }; // can_make_live: stable and not live (server decides); status: experimental | candidate | stable | deprecated
export type VersionList = { editable: boolean; live: string; latest: string; versions: VersionMeta[] };
export type VersionDetail = VersionMeta & { editable: boolean; changes: Change[]; groups: ScriptGroup[] };

export type Diff = {
  a: string;
  b: string;
  added: { id: string; variants: string[] }[];
  removed: { id: string }[];
  changed: { id: string; removed: string[]; added: string[] }[];
};

// POST /api/script/bump: what saving these changes would create. Saves nothing; the server picks the bump.
export type BumpPreview = { base_version: string; next_version: string; bump: "patch" | "minor"; reason: string };

export type EditBody = { base_version: string; changes: Change[]; note: string; author: string; confirm_locked: boolean };
export type EditProblem = { line_id: string; mood: string; index: number; reasons: string[] };

// A failed save: 422 invalid (problems per change), 409 conflict (a newer version exists), 403 read_only.
export class ScriptEditError extends Error {
  constructor(message: string, readonly status: number, readonly code: string, readonly problems: EditProblem[] = [], readonly latest?: string) {
    super(message);
  }
}

// Per-version numbers from Track A's script_version report. Optional: the server may not offer them yet.
export type VersionStats = { version: string; calls: number; outcomes: Record<string, number>; repeats: number; faq_misses: number; avg_call_s: number | null; avg_questions?: number | null; annoyed_or_repeat?: number | null };

export type Preview = { stop: () => void; ended: Promise<void> };

export type ScriptApi = {
  isMock: boolean;
  versions: () => Promise<VersionList>;
  version: (v: string) => Promise<VersionDetail>;
  diff: (a: string, b: string) => Promise<Diff>;
  edit: (b: EditBody) => Promise<VersionMeta>;
  bump: (b: EditBody) => Promise<BumpPreview>;
  makeLive: (v: string, rollback: boolean) => Promise<VersionMeta>;
  markStable: (v: string, note: string) => Promise<VersionMeta>;
  stats: () => Promise<VersionStats[] | null>;
  preview: (text: string, tone?: string) => Preview;
};
