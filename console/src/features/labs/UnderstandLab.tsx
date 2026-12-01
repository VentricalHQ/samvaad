import { useState } from "react";
import { Button, Card, ErrorState, Input, StatusPill } from "@/design-system";
import { type Lab, type UnderstandResult, labsApi } from "@/lib/labs";
import { fmtMs, pct, rulesAgreement } from "./model";

const AGREE = { agree: "The rules read it the same way.", differ: "The rules read it differently.", silent: "The rules had nothing specific to say." } as const;

// Understand: type what a customer said and see how Samjho reads it, next to what the deterministic rules make of the same line. Nothing is saved.
export function UnderstandLab({ lab }: { lab: Lab }) {
  const models = lab.models ?? [];
  const [text, setText] = useState("");
  const [stage, setStage] = useState("");
  const [prev, setPrev] = useState("");
  const [version, setVersion] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Error | null>(null);
  const [res, setRes] = useState<UnderstandResult | null>(null);

  const go = () => {
    if (!text.trim()) return;
    setBusy(true); setError(null);
    labsApi.understand({ text, stage: stage || undefined, prev: prev.trim() || undefined, version: version || undefined })
      .then(setRes, (e: Error) => { setRes(null); setError(e); })
      .finally(() => setBusy(false));
  };

  if (models.length === 0) return <Card className="p-4 text-sm text-muted">No Samjho model is on this machine, so there is nothing to try yet. Models are read from the data folder's <code>models</code> directory.</Card>;

  return (
    <div className="space-y-4">
      <Card className="space-y-4 p-4">
        <form onSubmit={(e) => { e.preventDefault(); go(); }} className="space-y-4">
          <label className="block text-sm"><span className="mb-1 block font-medium">What the customer said</span>
            <textarea value={text} onChange={(e) => setText(e.target.value)} rows={2} maxLength={500} lang="hi" placeholder="For example: mehenga hoga na" autoFocus
              className="w-full rounded-input border border-border bg-surface px-3 py-2 text-base focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60" />
          </label>
          <div className="grid gap-4 md:grid-cols-3">
            <label className="block text-sm"><span className="mb-1 block font-medium">Stage of the call (optional)</span>
              <select value={stage} onChange={(e) => setStage(e.target.value)} className="h-9 w-full rounded-input border border-border bg-surface px-2 text-sm">
                <option value="">Any stage</option>
                {(lab.stages ?? []).map((s) => <option key={s} value={s}>{s.replace(/_/g, " ")}</option>)}
              </select>
            </label>
            <label className="block text-sm md:col-span-2"><span className="mb-1 block font-medium">What the bot had just said (optional)</span><Input value={prev} onChange={(e) => setPrev(e.target.value)} maxLength={300} lang="hi" placeholder="Context helps: the same words read differently after different questions" /></label>
          </div>
          <label className="block text-sm md:max-w-md"><span className="mb-1 block font-medium">Samvaad release</span>
            <select value={version} onChange={(e) => setVersion(e.target.value)} className="h-9 w-full rounded-input border border-border bg-surface px-2 text-sm">
              <option value="">Current ({lab.default_model ?? "none"})</option>
              {models.map((m) => <option key={m.version} value={m.version}>Samvaad {m.version}{m.samjho ? ` · Samjho ${m.samjho}` : ""}{m.is_current ? " (current)" : ""} · {m.status}</option>)}
            </select>
          </label>
          <div className="flex flex-wrap items-center gap-3"><Button type="submit" disabled={!text.trim() || busy} loading={busy}>Read it</Button><span className="text-xs text-muted">Free and local. Nothing is saved to a call or the dataset.</span></div>
        </form>
      </Card>

      {error && <ErrorState error={error} />}

      {res && (
        <div className="grid gap-3 lg:grid-cols-2">
          <Card className="space-y-3 p-4">
            <div className="flex items-center justify-between gap-2"><h3 className="font-semibold">Samjho reads it as</h3><span className="text-xs text-muted">Samjho {res.version ?? "?"} · {fmtMs(res.ms)}</span></div>
            <p className="flex flex-wrap items-baseline gap-3"><span className="text-3xl font-semibold tracking-tight">{res.label.replace(/_/g, " ")}</span><span className="tabular text-lg text-muted">{pct(res.confidence)}</span></p>
            <ul className="space-y-1.5" aria-label="Candidates">
              {res.top.map((t) => (
                <li key={t.label} className="grid grid-cols-[8rem_1fr_3rem] items-center gap-2 text-sm">
                  <span className="truncate">{t.label.replace(/_/g, " ")}</span>
                  <span className="h-2 rounded-full bg-surface-2"><span className="block h-2 rounded-full bg-accent" style={{ width: pct(t.confidence) }} /></span>
                  <span className="tabular text-right text-muted">{pct(t.confidence)}</span>
                </li>
              ))}
            </ul>
            <p className="text-sm">
              {res.acts ? <StatusPill tone="success" className="normal-case">the call would act on it</StatusPill> : <StatusPill tone="neutral" className="normal-case">the call would ignore it</StatusPill>}
              <span className="ml-2 text-muted">
                {res.acts ? `Above ${pct(res.min_conf)} and allowed here.` : !res.allowed_here ? "This reading is not allowed at this stage." : `Below ${pct(res.min_conf)}, so the rules and the language model decide.`}
              </span>
            </p>
            {res.intent && <p className="text-xs text-muted">The call flow treats it as: <b className="text-text">{res.intent}</b>{res.detected ? ` (${res.detected})` : ""}.</p>}
          </Card>
          <Card className="space-y-3 p-4">
            <h3 className="font-semibold">What the rules make of it</h3>
            <dl className="grid grid-cols-[9rem_1fr] gap-y-2 text-sm">
              <dt className="text-muted">At any stage</dt><dd>{res.rules.global ?? <span className="text-muted">nothing specific</span>}</dd>
              <dt className="text-muted">For this stage</dt>
              <dd>{res.rules.stage ? <>{res.rules.stage.intent}{Object.keys(res.rules.stage.fields).length > 0 && <span className="text-muted"> · {Object.entries(res.rules.stage.fields).map(([k, v]) => `${k}: ${v}`).join(", ")}</span>}</> : <span className="text-muted">{stage ? "nothing specific" : "no stage chosen"}</span>}</dd>
            </dl>
            <p className="text-sm text-muted">{AGREE[rulesAgreement(res)]}</p>
          </Card>
        </div>
      )}
    </div>
  );
}
