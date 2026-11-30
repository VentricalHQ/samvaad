import { useEffect, useState } from "react";
import { StatusPill } from "@/design-system";
import { sunoView, writerView } from "@/lib/writerModel";
import type { ModelDetail, ModelSummary, ModelsApi } from "@/lib/models";
import { DASH, benchLabel, languageGroups, numText, pctText, sourcesOf, text } from "./model";

const H = ({ children }: { children: string }) => <h4 className="mb-1.5 text-[11px] font-medium uppercase tracking-wide text-subtle">{children}</h4>;

// What the model learned from: rows, sources and the corpus policy.
export function DataPanel({ model }: { model: ModelSummary }) {
  const src = sourcesOf(model.data?.sources);
  const policy = text(model.data?.corpus_policy);
  return (
    <section aria-label="Data">
      <H>Data</H>
      <p className="text-sm"><span className="tabular font-medium">{numText(model.data?.total_rows)}</span> rows{model.classes != null && <> · <span className="tabular">{model.classes}</span> classes</>}</p>
      {text(model.data?.description) && <p className="mt-0.5 text-sm text-muted">{text(model.data.description)}</p>}
      {src.items.length > 0 && (
        <table className="mt-2 w-full text-sm"><tbody>
          {src.items.map((s) => <tr key={s.name} className="border-t border-border first:border-0"><td className="py-1 pr-3 text-muted">{s.name}</td><td className="tabular py-1 text-right">{numText(s.rows)}</td></tr>)}
        </tbody></table>
      )}
      {src.note && <p className="mt-1 text-xs text-warning-fg">{src.note}</p>}
      {policy && <p className="mt-1 break-words text-xs text-subtle">{policy}</p>}
    </section>
  );
}

// Which languages work, in plain words, and how many rows each was trained on.
export function LanguagesPanel({ model }: { model: ModelSummary }) {
  const langs = languageGroups(model.languages);
  const l = model.languages;
  if (!langs.length && !l?.training_note) return null;
  return (
    <section aria-label="Languages">
      <H>Languages</H>
      <div className="space-y-1.5">
        {langs.map((g) => <div key={g.label} className="flex flex-wrap items-baseline gap-x-2"><StatusPill tone={g.tone} className="normal-case">{g.label}</StatusPill><span className="min-w-0 text-sm text-muted">{g.items.join(", ")}</span></div>)}
        {l?.notes && <p className="text-xs text-subtle">{l.notes}</p>}
        {l?.training_rows ? <p className="tabular text-xs text-subtle">trained on {Object.entries(l.training_rows).map(([k, n]) => `${k} ${numText(n as number)}`).join(" · ")}</p> : l?.training_note ? <p className="text-xs text-warning-fg">{l.training_note}</p> : null}
      </div>
    </section>
  );
}

// Per-class precision, recall and F1 for each benchmark, and accuracy by language. Loaded when the tab opens.
export function PerClassPanel({ api, model }: { api: ModelsApi; model: ModelSummary }) {
  const [detail, setDetail] = useState<ModelDetail | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let ok = true;
    api.detail(model.version, { family: model.family }).then((d) => ok && setDetail(d), (e: Error) => ok && setErr(e.message));
    return () => { ok = false; };
  }, [api, model.version, model.family]);
  if (err) return <p role="alert" className="text-sm text-danger-fg">{err}</p>;
  if (!detail) return <p className="text-sm text-muted">Loading…</p>;
  const benches = Object.entries(detail.record?.benchmarks ?? {}).filter(([, b]) => b && typeof b === "object");
  if (!benches.length) return <p className="text-sm text-muted">No benchmark results recorded for {model.version}.</p>;
  return (
    <div className="space-y-5">
      {benches.map(([name, b]) => {
        const rows = Object.entries(b.per_class ?? {});
        const langs = Object.entries(b.by_language ?? {});
        return (
          <section key={name} aria-label={benchLabel(name)}>
            <div className="mb-1.5 flex flex-wrap items-baseline gap-x-3"><h4 className="text-sm font-semibold">{benchLabel(name)}</h4><span className="tabular text-xs text-subtle">n={numText(b.n)} · accuracy {pctText(b.accuracy)} · macro-F1 {pctText(b.macro_f1)}</span></div>
            <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_16rem]">
              {rows.length > 0 ? (
                <div className="overflow-x-auto rounded-input border border-border">
                  <table className="w-full min-w-[28rem] text-sm">
                    <thead><tr className="border-b border-border bg-surface-2 text-left text-xs text-subtle"><th className="px-3 py-1.5 font-medium">Class</th><th className="px-3 py-1.5 text-right font-medium">Precision</th><th className="px-3 py-1.5 text-right font-medium">Recall</th><th className="px-3 py-1.5 text-right font-medium">F1</th><th className="px-3 py-1.5 text-right font-medium">Support</th></tr></thead>
                    <tbody>{rows.map(([c, m]) => <tr key={c} className="border-b border-border last:border-0"><td className="px-3 py-1">{c}</td><td className="tabular px-3 py-1 text-right">{pctText(m?.precision)}</td><td className="tabular px-3 py-1 text-right">{pctText(m?.recall)}</td><td className="tabular px-3 py-1 text-right">{pctText(m?.f1)}</td><td className="tabular px-3 py-1 text-right">{numText(m?.support)}</td></tr>)}</tbody>
                  </table>
                </div>
              ) : <p className="text-sm text-muted">{DASH} no per-class results</p>}
              {langs.length > 0 && (
                <div className="overflow-x-auto rounded-input border border-border self-start">
                  <table className="w-full text-sm">
                    <thead><tr className="border-b border-border bg-surface-2 text-left text-xs text-subtle"><th className="px-3 py-1.5 font-medium">Language</th><th className="px-3 py-1.5 text-right font-medium">n</th><th className="px-3 py-1.5 text-right font-medium">Accuracy</th></tr></thead>
                    <tbody>{langs.map(([k, v]) => <tr key={k} className="border-b border-border last:border-0"><td className="px-3 py-1">{k}</td><td className="tabular px-3 py-1 text-right">{numText(v?.n)}</td><td className="tabular px-3 py-1 text-right">{pctText(v?.accuracy)}</td></tr>)}</tbody>
                  </table>
                </div>
              )}
            </div>
          </section>
        );
      })}
    </div>
  );
}

const apct = (a: { pct: number | null } | null) => (a?.pct == null ? DASH : `${a.pct % 1 === 0 ? a.pct : a.pct.toFixed(1)}%`);

// How often this version agreed with the bot on live calls (it only watches: it never changes what the bot says). Asked once per page; a server without it shows a note.
export function LiveAgreementPanel({ api, version }: { api: ModelsApi; version: string }) {
  const [rows, setRows] = useState<import("@/lib/models").LiveAgreement[] | null | undefined>(undefined);
  useEffect(() => { let ok = true; api.liveAgreement().then((r) => ok && setRows(r), () => ok && setRows(null)); return () => { ok = false; }; }, [api]);
  const row = rows?.find((r) => r.version === version);
  return (
    <section aria-label="Live agreement">
      <H>Live agreement</H>
      {rows === undefined && <p className="text-sm text-muted">Loading…</p>}
      {rows === null && <p className="text-sm text-muted">Not available from the server yet.</p>}
      {rows && !row && <p className="text-sm text-muted">This version has not run on a live call yet.</p>}
      {row && (
        <dl className="space-y-1.5 text-sm">
          <div className="flex items-baseline justify-between gap-3" title="Samvaad Samjho's reading of each customer line against what the controller took it for"><dt className="text-muted">Intent reading</dt><dd className="tabular"><span className="font-semibold">{apct(row.intent)}</span>{row.intent && <span className="text-subtle"> of {row.intent.n} lines</span>}</dd></div>
          <div className="flex items-baseline justify-between gap-3" title="Samvaad Chuno's top pick against the line the bot said"><dt className="text-muted">Reply chooser</dt><dd className="tabular"><span className="font-semibold">{apct(row.chooser)}</span>{row.chooser && <span className="text-subtle"> of {row.chooser.n} turns{row.chooser.guessing ? `, ${row.chooser.guessing} guessing` : ""}</span>}</dd></div>
          {row.calls != null && <p className="tabular text-xs text-subtle">across {row.calls} calls</p>}
        </dl>
      )}
    </section>
  );
}

// The reply-writer has no benchmarks, so this shows its base model, training rows, how it did on the harsh/other replies against Sarvam, and speed.
export function WriterPanel({ record }: { record: unknown }) {
  const w = writerView(record);
  const row = (label: string, v: string | null) => v ? <div className="flex items-baseline justify-between gap-3"><dt className="text-muted">{label}</dt><dd className="tabular text-right">{v}</dd></div> : null;
  const ms = (v: number | null) => (v == null ? null : `${Math.round(v)} ms`);
  return (
    <section aria-label="Reply writer">
      <H>Reply writer</H>
      <dl className="space-y-1 text-sm">
        {row("Base model", w.baseModel)}
        {row("Adapter", w.adapter ? `${w.adapter}${w.hosted === false ? " (not hosted)" : ""}` : null)}
        {row("Trained on", w.trainRows != null ? `${numText(w.trainRows)} rows${w.validRows != null ? `, ${numText(w.validRows)} to check` : ""}` : null)}
        {w.eval60 && <>
          {row(`Passed all checks (of ${w.eval60.n})`, w.eval60.passAll != null ? String(w.eval60.passAll) : null)}
          {row("Harsh replies passed", w.eval60.harsh)}
          {row("Other replies passed", w.eval60.other)}
          {row("Sarvam, harsh", w.eval60.sarvamHarsh)}
          {row("Sarvam, other", w.eval60.sarvamOther)}
        </>}
        {w.latency && <>
          {row("Full reply, median / p95", [ms(w.latency.fullP50), ms(w.latency.fullP95)].filter(Boolean).join(" / ") || null)}
          {row("Streamed, median / p95", [ms(w.latency.streamedP50), ms(w.latency.streamedP95)].filter(Boolean).join(" / ") || null)}
        </>}
      </dl>
      {w.latency?.note && <p className="mt-1 text-xs text-subtle">{w.latency.note}</p>}
      {!w.baseModel && !w.eval60 && !w.latency && w.trainRows == null && <p className="text-sm text-muted">No details recorded for this writer.</p>}
    </section>
  );
}

// Samvaad Suno (the listener) has no benchmarks either: what it is built on, how it runs and the audio it takes.
export function SunoPanel({ record }: { record: unknown }) {
  const v = sunoView(record);
  const rows: [string, string | null][] = [["Base model", v.baseModel], ["Tuning", v.tuning], ["Runtime", v.runtime], ["Audio", v.audio], ["End of speech", v.endpointing], ["Against Sarvam", v.versusSarvam ?? "not measured yet"], ["Status", v.status]];
  return (
    <section aria-label="Listener">
      <H>Listener</H>
      <dl className="space-y-1 text-sm">{rows.filter(([, x]) => x).map(([k, x]) => <div key={k} className="flex items-baseline justify-between gap-3"><dt className="text-muted">{k}</dt><dd className="tabular text-right">{x}</dd></div>)}</dl>
      {v.note && <p className="mt-1 text-xs text-subtle">{v.note}</p>}
    </section>
  );
}
