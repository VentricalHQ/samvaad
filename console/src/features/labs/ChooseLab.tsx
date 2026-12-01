import { useEffect, useState } from "react";
import { Button, Card, ErrorState, StatusPill } from "@/design-system";
import { type ChooseResult, type Lab, type LineOption, labsApi } from "@/lib/labs";
import { LinePicker } from "./LinePicker";
import { pct } from "./model";

// Choose: give Chuno a few candidate lines and what the customer meant, and see how it ranks them against the controller's own pick. Nothing is saved.
export function ChooseLab({ lab }: { lab: Lab }) {
  const scripts = lab.scripts ?? ["live"];
  const [script, setScript] = useState(scripts[0]);
  const [lines, setLines] = useState<LineOption[]>([]);
  const [picked, setPicked] = useState<string[]>([]);
  const [label, setLabel] = useState("price");
  const [prev, setPrev] = useState("");
  const [version, setVersion] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Error | null>(null);
  const [res, setRes] = useState<ChooseResult | null>(null);

  useEffect(() => { setPicked([]); setPrev(""); setRes(null); labsApi.chooseLines(script).then((r) => setLines(r.lines), (e: Error) => setError(e)); }, [script]);
  const go = () => {
    setBusy(true); setError(null);
    labsApi.choose({ label, candidates: picked, prev_line: prev || undefined, version: version || undefined, script }).then(setRes, (e: Error) => { setRes(null); setError(e); }).finally(() => setBusy(false));
  };
  const models = lab.models ?? [];

  return (
    <div className="space-y-4">
      <Card className="space-y-4 p-4">
        <div className="grid gap-4 md:grid-cols-3">
          <label className="block text-sm"><span className="mb-1 block font-medium">Script</span>
            <select value={script} onChange={(e) => setScript(e.target.value)} className="h-9 w-full rounded-input border border-border bg-surface px-2 text-sm">{scripts.map((s) => <option key={s}>{s}</option>)}</select></label>
          <label className="block text-sm"><span className="mb-1 block font-medium">What the customer meant</span>
            <select value={label} onChange={(e) => setLabel(e.target.value)} className="h-9 w-full rounded-input border border-border bg-surface px-2 text-sm">{(lab.labels ?? [label]).map((l) => <option key={l} value={l}>{l.replace(/_/g, " ")}</option>)}</select></label>
          <label className="block text-sm"><span className="mb-1 block font-medium">What the bot had just said (optional)</span>
            <select value={prev} onChange={(e) => setPrev(e.target.value)} className="h-9 w-full rounded-input border border-border bg-surface px-2 text-sm"><option value="">Nothing</option>{lines.map((l) => <option key={l.id} value={l.id}>{l.id}</option>)}</select></label>
        </div>
        <LinePicker lines={lines} picked={picked} onChange={setPicked} max={12} label="Candidate lines" />
        <p className="text-xs text-muted">The first line you pick stands in for the controller's own choice.</p>
        <label className="block text-sm md:max-w-md"><span className="mb-1 block font-medium">Samvaad release</span>
          <select value={version} onChange={(e) => setVersion(e.target.value)} className="h-9 w-full rounded-input border border-border bg-surface px-2 text-sm">
            <option value="">Current ({lab.default_model ?? "none"})</option>
            {models.map((m) => <option key={m.version} value={m.version}>Samvaad {m.version}{m.chuno ? ` · Chuno ${m.chuno}` : ""}{m.is_current ? " (current)" : ""}</option>)}
          </select></label>
        <div className="flex items-center gap-3"><Button onClick={go} disabled={picked.length === 0 || busy} loading={busy}>Rank them</Button><span className="text-xs text-muted">Free and local.</span></div>
      </Card>
      {error && <ErrorState error={error} />}
      {res && (
        <Card className="space-y-3 p-4">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="font-semibold">Chuno {res.chuno ?? res.chooser_version ?? ""}</h3>
            {res.guess ? <StatusPill tone="warning" className="normal-case">kept the controller's pick{res.reason ? `: ${res.reason.replace(/_/g, " ")}` : ""}</StatusPill>
              : res.id === res.controller_pick ? <StatusPill tone="success" className="normal-case">agrees with the controller</StatusPill> : <StatusPill tone="neutral" className="normal-case">would say something else</StatusPill>}
          </div>
          <ol className="space-y-2">
            {res.ranked.map((r, i) => (
              <li key={r.id} className="space-y-1">
                <div className="grid grid-cols-[1.5rem_1fr_3rem] items-center gap-2 text-sm"><span className="text-muted">{i + 1}</span>
                  <span className="h-2 rounded-full bg-surface-2"><span className="block h-2 rounded-full bg-accent" style={{ width: pct(r.score) }} /></span><span className="tabular text-right">{pct(r.score)}</span></div>
                <p className="pl-8 text-sm"><span className="font-mono text-xs text-muted">{r.id}{r.id === res.controller_pick ? " · controller's pick" : ""}</span><br /><span lang="hi">{res.texts[r.id]}</span></p>
              </li>
            ))}
            {res.ranked.length === 0 && <li className="text-sm text-muted">Chuno had nothing to rank{res.reason ? ` (${res.reason.replace(/_/g, " ")})` : ""}.</li>}
          </ol>
          <p className="text-xs text-muted">{res.label_support} training turns back this label. Scores are each line's share among the candidates you gave.</p>
        </Card>
      )}
    </div>
  );
}
