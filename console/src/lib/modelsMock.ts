import type { Bench, BundleComponent, Changelog, Compare, Family, MetricChange, ModelDetail, ModelList, ModelSummary, ModelsApi, PerClass } from "./models";

// A fake registry with the server's rules (a benchmark is comparable only when its hash matches; a bundle is stable only if every
// component is), so the page can be built and shown before the server does.
const CLASSES = ["price", "think_later", "ask_family", "trust", "maintenance", "not_interested", "answer", "question"];
const pc = (base: number, wobble: number): PerClass =>
  Object.fromEntries(CLASSES.map((c, i) => [c, { precision: base + ((i * 7) % 5) * wobble, recall: base - ((i * 3) % 4) * wobble, f1: Math.round((base + (((i * 5) % 3) - 1) * wobble) * 1000) / 1000, support: 20 + i * 6 }]));
const bench = (acc: number, f1: number, n: number, hash: string): Bench & { per_class: PerClass } => ({ accuracy: acc, macro_f1: f1, n, hash, per_class: pc(f1, 0.02) });
const metric = (label: string, from: number, to: number): MetricChange => ({ label, metric: "accuracy", from, to, delta: Math.round((to - from) * 1000) / 1000, text: `${label}: ${(from * 100).toFixed(1)}% -> ${(to * 100).toFixed(1)}%` });

type Rec = ModelSummary & { per: Record<string, Bench & { per_class: PerClass }> };
const m = (version: string, o: Partial<ModelSummary>, per: Rec["per"]): Rec => {
  const r: Rec = {
    version, family: "intent", family_name: "Samvaad Intent", kind: "release", aliases: [], is_current: false, created_at: null, released_at: null, status: "stable", origin: "trained", bump: "minor", bump_reason: null, note: null,
    parent: null, promoted_from: null, released_as: null, git_commit: null, groups: ["objection", "intent"], classes: CLASSES.length,
    data: { total_rows: null, hash: null, description: null, corpus: null, sources: null, corpus_policy: null },
    benchmarks: Object.fromEntries(Object.entries(per).map(([k, v]) => [k, { accuracy: v.accuracy, macro_f1: v.macro_f1, n: v.n, hash: v.hash }])),
    latency: { p50_ms: null, p95_ms: null }, per, ...o,
  };
  return r;
};

const RUNS: Rec[] = [
  m("1.0.0", { status: "deprecated", bump: "initial", bump_reason: "first release", created_at: "2026-11-12T10:00:00Z", released_at: "2026-11-12T12:00:00Z", origin: "backfilled", aliases: ["v4"],
    data: { total_rows: 1840, hash: "d41a07", description: "Hand-labelled remarks from the first 300 calls", corpus: null, sources: [{ name: "real_calls", rows: 1840 }], corpus_policy: null }, latency: { p50_ms: 6, p95_ms: 14 },
    changelog: { summary: "First classifier, trained on 1,840 hand-labelled remarks.", data: { added: 1840, removed: 0, note: "all rows are from real calls" }, features: ["word and character n-grams"], labels: { added: CLASSES.slice(0, 6), removed: [] }, unknowns: ["exact files and hashes were not recorded"] } },
    { real_bot_calls: bench(0.81, 0.74, 212, "bb01"), gold: bench(0.84, 0.77, 120, "gg01") }),
  m("1.0.5", { status: "deprecated", bump: "patch", bump_reason: "assigned by hand when versions became semantic (history)", created_at: "2026-11-15T09:00:00Z", origin: "backfilled", parent: "1.0.0",
    data: { total_rows: null, hash: null, description: "same 1840 rows as 1.0.0", corpus: null, sources: "UNKNOWN: exact files and hashes were not recorded", corpus_policy: null },
    languages: { supported: ["hi"], partial: [], unsupported: ["mr"], names: { hi: "Hindi (Devanagari)", mr: "Marathi" }, training_rows: null, training_note: "UNKNOWN: this version has no training manifest, so rows per language were not recorded" } },
    { real_bot_calls: bench(0.83, 0.76, 212, "bb01") }),
  m("1.1.0", { status: "deprecated", bump: "minor", bump_reason: "added the human-call corpus", created_at: "2026-11-19T09:00:00Z", released_at: "2026-11-19T11:30:00Z", parent: "1.0.0",
    data: { total_rows: 3420, hash: "7be2c9", description: "Real calls plus uploaded human calls", corpus: "human_v1", sources: [{ name: "real_calls", rows: 1840 }, { name: "human_calls", rows: 1580 }], corpus_policy: "labelled by reviewers only" }, latency: { p50_ms: 6, p95_ms: 15 },
    changelog: { summary: "Learns from uploaded human calls as well.", parent: "1.0.0", data: { added: 1580, removed: 0, by_source: { human_calls: { added: 1580, removed: 0, kept: 0 }, real_calls: { added: 0, removed: 0, kept: 1840 } } }, features: ["question-word features"], metrics: { real_bot_calls: metric("212 real bot turns", 0.81, 0.86), gold: metric("120 gold turns", 0.84, 0.88) } } },
    { real_bot_calls: bench(0.86, 0.8, 212, "bb01"), gold: bench(0.88, 0.82, 120, "gg01") }),
  m("1.1.1", { status: "stable", bump: "patch", bump_reason: "retrained on newly reviewed remarks", created_at: "2026-11-24T09:00:00Z", released_at: "2026-11-24T10:00:00Z", parent: "1.1.0",
    data: { total_rows: 3555, hash: "c3a8e1", description: "As 1.1.0 plus 135 reviewed remarks", corpus: "human_v1", sources: [{ name: "real_calls", rows: 1975 }, { name: "human_calls", rows: 1580 }], corpus_policy: "labelled by reviewers only" }, latency: { p50_ms: 6, p95_ms: 15 },
    changelog: { summary: "135 more reviewed remarks, nothing else.", parent: "1.1.0", data: { added: 135, removed: 0 }, fixes: ["“baad mein dekhte hain” is no longer taken for a price worry"], metrics: { real_bot_calls: metric("212 real bot turns", 0.86, 0.87), gold: metric("120 gold turns", 0.88, 0.88) } } },
    { real_bot_calls: bench(0.87, 0.81, 212, "bb01"), gold: bench(0.88, 0.83, 120, "gg01") }),
  m("2.0.0", { status: "stable", bump: "major", bump_reason: "new benchmark set and a wider class list", created_at: "2026-11-26T09:00:00Z", released_at: "2026-11-26T15:00:00Z", parent: "1.1.1", is_current: true, classes: 11, git_commit: "8a6c7dc",
    data: { total_rows: 5210, hash: "91f0aa", description: "Corpus v2: the 1.1.x data plus script-v2 simulated calls", corpus: true, sources: [{ name: "real_calls", rows: 1975 }, { name: "human_calls", rows: 1580 }, { name: "simulated", rows: 1655 }], corpus_policy: { other_cap: 1500, label_policy: "v1: drop noise, ack after question -> answer", noise_dropped: 1734 } }, latency: { p50_ms: 7, p95_ms: 18 },
    languages: { supported: ["hi", "hi-Latn", "hi-en"], partial: ["en"], unsupported: ["mr", "other"], names: { hi: "Hindi (Devanagari)", "hi-Latn": "Romanised Hindi / Hinglish", "hi-en": "Hindi-English code-mix", en: "English phrases inside Hinglish", mr: "Marathi" }, notes: "en is partial: English phrases inside Hinglish work; full English sentences are untested.", training_rows: { "hi-Latn": 3888, hi: 1866, "hi-en": 336, en: 83 } },
    changelog: { summary: "Three new label groups (other, language, answer slots) and 1,655 simulated calls from script v2.", parent: "1.1.1", data: { added: 1655, removed: 0, by_source: { simulated: { added: 1655, removed: 0, kept: 0 }, real_calls: { added: 0, removed: 0, kept: 1975 }, human_calls: { added: 0, removed: 0, kept: 1580 } }, note: "simulated rows are training-only" },
      features: ["previous agent line as context", "consonant-skeleton words"], labels: { added: ["other", "language", "slot_morning", "slot_noon", "slot_evening"], removed: [] }, fixes: ["a plain acknowledgement after a question is an answer, not noise"],
      metrics: { real_bot_calls: metric("260 real bot turns", 0.87, 0.9) }, notes: "The benchmark set changed, so earlier corpus-test scores do not carry over.", unknowns: [] } },
    { real_bot_calls: bench(0.9, 0.86, 260, "bb02"), corpus_test: bench(0.93, 0.89, 400, "cc02") }),
  m("2.0.0-exp.1", { kind: "experiment", status: "experimental", bump: null, bump_reason: null, note: "Baseline: no context", created_at: "2026-11-26T16:00:00Z", parent: "1.1.1", promoted_from: null, released_as: null,
    data: { total_rows: 5210, hash: "91f0aa", description: null, corpus: true, sources: null, corpus_policy: null }, latency: { p50_ms: 6, p95_ms: 15 },
    changelog: { hypothesis: "Baseline for the context test", variant: "The remark alone, no agent line", result: { baseline: null, metrics: {}, text: "Reference run." }, verdict: "kept" } },
    { real_bot_calls: bench(0.86, 0.81, 260, "bb02") }),
  m("2.0.0-exp.2", { kind: "experiment", status: "experimental", bump: null, bump_reason: null, note: "+ the agent's previous line", created_at: "2026-11-26T17:00:00Z", parent: "1.1.1", released_as: "2.0.0",
    data: { total_rows: 5210, hash: "91f0aa", description: null, corpus: true, sources: null, corpus_policy: null }, latency: { p50_ms: 7, p95_ms: 18 },
    changelog: { hypothesis: "Does the previous agent line help?", variant: "+ the agent's previous line (the sibling baseline has no context)", result: { baseline: "2.0.0-exp.1", metrics: { real_bot_calls: metric("260 real bot turns", 0.86, 0.9) }, text: "260 real bot turns: 86.0% -> 90.0%" }, verdict: "promoted" } },
    { real_bot_calls: bench(0.9, 0.86, 260, "bb02") }),
  m("2.0.0-exp.3", { kind: "experiment", status: "experimental", bump: null, bump_reason: null, note: "Larger C", created_at: "2026-11-26T18:00:00Z", parent: "1.1.1",
    data: { total_rows: 5210, hash: "91f0aa", description: null, corpus: true, sources: null, corpus_policy: null }, latency: { p50_ms: 9, p95_ms: 22 },
    changelog: { hypothesis: "A larger regularisation constant fits the small classes better", variant: "C = 10 instead of 1", result: { baseline: "2.0.0-exp.2", metrics: { real_bot_calls: metric("260 real bot turns", 0.9, 0.89) }, text: "260 real bot turns: 90.0% -> 89.0%" }, verdict: "discarded" } },
    { real_bot_calls: bench(0.89, 0.85, 260, "bb02") }),
  // the reply chooser: its own family and version line
  m("1.0.0", { family: "reply-chooser", family_name: "Samvaad Chooser", status: "candidate", bump: "initial", bump_reason: "first chooser, trained on reviewed replies", created_at: "2026-11-26T12:00:00Z", released_at: "2026-11-26T13:00:00Z", is_current: true, classes: 5,
    data: { total_rows: 960, hash: "ab12cd", description: "Reviewed bot replies with the customer's next turn", corpus: null, sources: [{ name: "reviewed_replies", rows: 960 }], corpus_policy: null }, latency: { p50_ms: 4, p95_ms: 9 },
    changelog: { summary: "Picks which reply the bot says next.", data: { added: 960, removed: 0 }, features: ["customer's next turn as the label"], metrics: {}, unknowns: ["no earlier version to compare with"] } },
    { real_bot_calls: bench(0.78, 0.7, 150, "rc01") }),
];

const strip = ({ per: _per, ...s }: Rec): ModelSummary => { void _per; return s; };
const display = (r: ModelSummary) => `${r.family_name} ${r.version}${r.status ? ` · ${r.status}` : ""}${r.is_current ? " · current" : ""}`;
const withDisplay = (r: Rec): ModelSummary => { const s = strip(r); return { ...s, display: display(s) }; };

// Bundles: "Samvaad 2.0.0" = an intent model + a chooser. Stable only if every component is; all deprecated is deprecated.
const BUNDLE_DEFS: { version: string; bump: ModelSummary["bump"]; reason: string; at: string; current?: boolean; parts: [string, string][]; changelog: Changelog; set?: string }[] = [
  { version: "2.0.0", bump: "major", reason: "intent 2.0.0 with the first reply chooser", at: "2026-11-26T15:00:00Z", current: true, parts: [["intent", "2.0.0"], ["reply-chooser", "1.0.0"]],
    changelog: { summary: "A wider intent model and the first reply chooser, released together.", data: { added: 2615, removed: 0 }, features: ["Samvaad Chooser 1.0.0 picks the next reply", "intent reads the previous agent line"], metrics: { real_bot_calls: metric("260 real bot turns", 0.87, 0.9) }, unknowns: ["chooser has no earlier version to compare with"] } },
  { version: "1.1.1", bump: "patch", reason: "intent 1.1.1, no chooser yet", at: "2026-11-24T10:00:00Z", parts: [["intent", "1.1.1"]],
    changelog: { summary: "135 more reviewed remarks.", data: { added: 135, removed: 0 }, fixes: ["“baad mein dekhte hain” is no longer taken for a price worry"], metrics: { real_bot_calls: metric("212 real bot turns", 0.86, 0.87) } } },
  { version: "1.0.0", bump: "initial", reason: "the first bundle", at: "2026-11-12T12:00:00Z", parts: [["intent", "1.0.0"]], changelog: { summary: "The first classifier on its own.", unknowns: ["exact training files were not recorded"] } },
];
const findComp = (family: string, version: string) => RUNS.find((r) => r.family === family && r.version === version);
const bundleStatus = (parts: (Rec | undefined)[]) => {
  const st = parts.map((p) => p?.status);
  return st.every((s) => s === "stable") ? "stable" : st.every((s) => s === "deprecated") ? "deprecated" : "candidate";
};
function bundles(): ModelSummary[] {
  return BUNDLE_DEFS.map((d) => {
    const parts = d.parts.map(([f, v]) => findComp(f, v));
    const components: BundleComponent[] = d.parts.map(([f, v], i) => ({ family: f, family_name: parts[i]?.family_name, version: v, status: parts[i]?.status ?? null }));
    const b: ModelSummary = { ...strip(m(d.version, {}, {})), family: "samvad", family_name: "Samvaad", kind: "release", status: bundleStatus(parts), is_current: !!d.current, created_at: d.at, released_at: d.at, bump: d.bump, bump_reason: d.reason, components, changelog: d.changelog, origin: null, classes: null, benchmarks: {}, latency: { p50_ms: null, p95_ms: null } };
    return { ...b, display: `Samvaad ${b.version}${b.status ? ` · ${b.status}` : ""}${b.is_current ? " · current" : ""}` };
  });
}

export function createModelsMock(delayMs = 0): ModelsApi {
  const wait = <T,>(x: T) => new Promise<T>((r) => setTimeout(() => r(JSON.parse(JSON.stringify(x))), delayMs));
  const find = (v: string, family = "intent") => { const r = RUNS.find((x) => x.family === family && (x.version === v || x.aliases.includes(v))); if (!r) throw Object.assign(new Error(`No such model version: ${v}`), { status: 404 }); return r; };
  return {
    isMock: true,
    families: async () => wait<Family[]>([{ family: "intent", models: RUNS.filter((r) => r.family === "intent").length, current: "2.0.0" }, { family: "reply-chooser", models: 1, current: "1.0.0" }]),
    list: async ({ all, family = "intent", view = "bundles" }) => {
      if (view === "bundles") return wait<ModelList>({ view: "bundles", current: "2.0.0", source: "file", experiments_hidden: 0, models: bundles() });
      const shown = RUNS.filter((r) => r.family === family && (all || r.kind === "release"));
      return wait<ModelList>({ view: "components", family, current: family === "intent" ? "2.0.0" : "1.0.0", source: "file", experiments_hidden: all ? 0 : RUNS.filter((r) => r.family === family && r.kind !== "release").length, models: shown.map(withDisplay) });
    },
    detail: async (v, o) => {
      if (o?.view === "bundles") {
        const b = bundles().find((x) => x.version === v);
        if (!b) throw Object.assign(new Error(`No such bundle: ${v}`), { status: 404 });
        const components = (b.components ?? []).map((c) => { const r = findComp(c.family, c.version); return r ? { ...c, model: withDisplay(r) } : c; });
        return wait<ModelDetail>({ ...b, components, source: "file", record: {} });
      }
      const r = find(v, o?.family);
      return wait<ModelDetail>({ ...withDisplay(r), source: "file", record: { benchmarks: r.per } });
    },
    liveAgreement: async () => wait([
      { version: "2.0.0", calls: 9, intent: { n: 80, agree: 61, pct: 76.3 }, chooser: { n: 38, agree: 22, pct: 57.9, guessing: 6 } },
      { version: "1.1.1", calls: 31, intent: { n: 260, agree: 190, pct: 73.1 }, chooser: null },
    ]),
    compare: async (a, b, family) => {
      const ra = find(a, family), rb = find(b, family);
      const benchmarks: Compare["benchmarks"] = {};
      for (const name of [...new Set([...Object.keys(ra.per), ...Object.keys(rb.per)])].sort()) {
        const x = ra.per[name], y = rb.per[name];
        if (!x || !y) { benchmarks[name] = { comparable: false, reason: `only in ${x ? ra.version : rb.version}` }; continue; }
        if (x.hash !== y.hash) { benchmarks[name] = { comparable: false, reason: "the benchmark set changed between the two versions", n: [x.n, y.n], a: { accuracy: x.accuracy, macro_f1: x.macro_f1 }, b: { accuracy: y.accuracy, macro_f1: y.macro_f1 } }; continue; }
        const d = (k: "accuracy" | "macro_f1") => Math.round(((y[k] ?? 0) - (x[k] ?? 0)) * 10000) / 10000;
        benchmarks[name] = { comparable: true, n: [x.n, y.n], a: { accuracy: x.accuracy, macro_f1: x.macro_f1 }, b: { accuracy: y.accuracy, macro_f1: y.macro_f1 }, delta: { accuracy: d("accuracy"), macro_f1: d("macro_f1") },
          per_class_f1_delta: Object.fromEntries(Object.keys({ ...x.per_class, ...y.per_class }).sort().map((c) => [c, Math.round(((y.per_class[c]?.f1 ?? 0) - (x.per_class[c]?.f1 ?? 0)) * 1000) / 1000])) };
      }
      const src = (r: Rec) => new Map((Array.isArray(r.data.sources) ? r.data.sources : []).map((s) => [s.name, s.rows ?? 0]));
      const sa = src(ra), sb = src(rb);
      const diff = Array.isArray(ra.data.sources) && Array.isArray(rb.data.sources) ? { source: {
        added: [...sb].filter(([k]) => !sa.has(k)).map(([k, n]) => ({ name: k, rows: n })),
        removed: [...sa].filter(([k]) => !sb.has(k)).map(([k, n]) => ({ name: k, rows: n })),
        kept: [...sb].filter(([k]) => sa.has(k)).map(([k, n]) => ({ name: k, rows: n, was: sa.get(k) })),
      } } : null;
      return wait<Compare>({ a: withDisplay(ra), b: withDisplay(rb), benchmarks, data_diff: diff, data_diff_note: diff ? null : "manifests are not available for both versions here", latency: { a: ra.latency, b: rb.latency } });
    },
  };
}
