import { useEffect, useState } from "react";
import { Button, Card, ErrorState, StatusPill } from "@/design-system";
import { type Lab, type LineOption, type WriteResult, labsApi } from "@/lib/labs";
import { LinePicker } from "./LinePicker";
import { fmtMs } from "./model";

// Write: give Likho what the controller wants said and what the customer said, and see the reply it writes, the checks it passes, and the approved line it falls back to.
export function WriteLab({ lab }: { lab: Lab }) {
  const scripts = lab.scripts ?? ["live"];
  const [script, setScript] = useState(scripts[0]);
  const [lines, setLines] = useState<LineOption[]>([]);
  const [moves, setMoves] = useState<string[]>([]);
  const [customer, setCustomer] = useState("");
  const [label, setLabel] = useState("price");
  const [persona, setPersona] = useState("pari");
  const [stage, setStage] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Error | null>(null);
  const [res, setRes] = useState<WriteResult | null>(null);
  useEffect(() => { setMoves([]); setRes(null); labsApi.chooseLines(script).then((r) => setLines(r.lines), (e: Error) => setError(e)); }, [script]);

  const go = () => {
    setBusy(true); setError(null);
    labsApi.write({ customer, label, moves, script, persona, stage: stage || undefined }).then(setRes, (e: Error) => { setRes(null); setError(e); }).finally(() => setBusy(false));
  };
  return (
    <div className="space-y-4">
      {lab.writer_available === false && (
        <Card className="border-warning-bg bg-warning-bg/60 p-3 text-sm text-warning-fg">Likho's server is not reachable at {lab.writer_url}. Start the writer server there, or set <code>LABS_WRITER_URL</code> to where it runs.</Card>
      )}
      <Card className="space-y-4 p-4">
        <label className="block text-sm"><span className="mb-1 block font-medium">What the customer said</span>
          <textarea value={customer} onChange={(e) => setCustomer(e.target.value)} rows={2} maxLength={500} lang="hi" placeholder="For example: mehenga hoga na"
            className="w-full rounded-input border border-border bg-surface px-3 py-2 text-base focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60" /></label>
        <div className="grid gap-4 md:grid-cols-4">
          <label className="block text-sm"><span className="mb-1 block font-medium">Script</span>
            <select value={script} onChange={(e) => setScript(e.target.value)} className="h-9 w-full rounded-input border border-border bg-surface px-2 text-sm">{scripts.map((s) => <option key={s}>{s}</option>)}</select></label>
          <label className="block text-sm"><span className="mb-1 block font-medium">What it meant</span>
            <select value={label} onChange={(e) => setLabel(e.target.value)} className="h-9 w-full rounded-input border border-border bg-surface px-2 text-sm">{LABELS.map((l) => <option key={l} value={l}>{l.replace(/_/g, " ")}</option>)}</select></label>
          <label className="block text-sm"><span className="mb-1 block font-medium">Voice of</span>
            <select value={persona} onChange={(e) => setPersona(e.target.value)} className="h-9 w-full rounded-input border border-border bg-surface px-2 text-sm">{(lab.personas ?? ["pari"]).map((p) => <option key={p}>{p}</option>)}</select></label>
          <label className="block text-sm"><span className="mb-1 block font-medium">Call stage</span>
            <select value={stage} onChange={(e) => setStage(e.target.value)} className="h-9 w-full rounded-input border border-border bg-surface px-2 text-sm"><option value="">Any</option>{(lab.stages ?? []).map((s) => <option key={s} value={s}>{s.replace(/_/g, " ")}</option>)}</select></label>
        </div>
        <LinePicker lines={lines} picked={moves} onChange={setMoves} max={6} label="What the controller wants said (approved lines)" />
        <div className="flex items-center gap-3"><Button onClick={go} disabled={!customer.trim() || moves.length === 0 || busy || lab.writer_available === false} loading={busy}>Write it</Button><span className="text-xs text-muted">Free and local. Nothing is saved.</span></div>
      </Card>
      {error && <ErrorState error={error} />}
      {res && (
        <div className="grid gap-3 lg:grid-cols-2">
          <Card className="space-y-2 p-4">
            <div className="flex flex-wrap items-center gap-2"><h3 className="font-semibold">Likho wrote</h3>
              {res.used ? <StatusPill tone={res.checks.length ? "warning" : "success"} className="normal-case">{res.checks.length ? "wrote, with check problems" : "passed the checks"}</StatusPill> : <StatusPill tone="warning" className="normal-case">not used</StatusPill>}
              <span className="tabular ml-auto text-xs text-muted">{fmtMs(res.ms)}</span></div>
            <p lang="hi" className="min-h-[3rem] text-lg leading-relaxed">{res.written ?? <span className="text-muted">Nothing usable: the call would say the approved lines.</span>}</p>
            {res.checks.length > 0 && <p className="text-xs text-warning-fg">Checks: {res.checks.join(", ")}</p>}
            <dl className="grid grid-cols-[8rem_1fr] gap-x-3 gap-y-0.5 text-xs">{Object.entries(res.meta).map(([k, v]) => <div key={k} className="contents"><dt className="text-muted">{k.replace(/_/g, " ")}</dt><dd className="break-words">{typeof v === "object" ? JSON.stringify(v) : String(v)}</dd></div>)}</dl>
          </Card>
          <Card className="space-y-2 p-4"><h3 className="font-semibold">The approved line it falls back to</h3><p lang="hi" className="text-base leading-relaxed text-muted">{res.fallback}</p></Card>
        </div>
      )}
    </div>
  );
}

// The readings Likho is offered (objections plus ask_family and dnc), then the common ones.
const LABELS = ["price", "monsoon", "maintenance", "roof_safety", "think_later", "trust", "competitor", "ask_family", "dnc", "question", "answer", "not_interested", "hurry", "repeat"];
