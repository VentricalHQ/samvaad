import { useEffect, useMemo, useState } from "react";
import { ApiError } from "@/lib/api";
import { Button, Card, Disclosure, ErrorState, Input, StatusPill } from "@/design-system";
import { type LabEngine, type ListenRun, labsApi } from "@/lib/labs";
import { allAgree, confidenceNote, costFromMessage, fmtMs, paidPicked } from "./model";

// Listen: run one recorded clip through one or more listeners and put the transcripts side by side. Nothing is saved.
export function ListenLab({ engines, maxInr }: { engines: LabEngine[]; maxInr: number }) {
  const [file, setFile] = useState<File | null>(null);
  const [url, setUrl] = useState<string | null>(null);
  const [picked, setPicked] = useState<string[]>(() => engines.filter((e) => e.available && !e.paid).map((e) => e.id));
  const [channel, setChannel] = useState(0);
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [busy, setBusy] = useState(false);
  const [run, setRun] = useState<ListenRun | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [confirm, setConfirm] = useState<string | null>(null);

  useEffect(() => { if (!file) { setUrl(null); return; } const u = URL.createObjectURL(file); setUrl(u); return () => URL.revokeObjectURL(u); }, [file]);
  const paid = useMemo(() => paidPicked(engines, picked), [engines, picked]);
  const toggle = (id: string) => { setConfirm(null); setPicked((p) => (p.includes(id) ? p.filter((x) => x !== id) : [...p, id])); };

  const go = (allowPaid: boolean) => {
    if (!file || picked.length === 0) return;
    setBusy(true); setError(null); setConfirm(null);
    labsApi.listen({ file, engines: picked, channel, start: Number(start) || undefined, end: Number(end) || undefined, allowPaid })
      .then((r) => setRun(r), (e: Error) => { if (e instanceof ApiError && e.status === 409) setConfirm(e.message); else setError(e); })
      .finally(() => setBusy(false));
  };

  return (
    <div className="space-y-4">
      <Card className="space-y-4 p-4">
        <div className="grid gap-4 md:grid-cols-2">
          <label className="block text-sm"><span className="mb-1 block font-medium">Audio clip (WAV)</span>
            <input type="file" accept=".wav,audio/wav" onChange={(e) => { setFile(e.target.files?.[0] ?? null); setRun(null); setError(null); setConfirm(null); }} className="block w-full text-sm" />
          </label>
          {url && <audio controls src={url} className="w-full self-end" />}
        </div>
        <div className="grid gap-4 sm:grid-cols-3">
          <label className="block text-sm"><span className="mb-1 block font-medium">Channel</span>
            <select value={channel} onChange={(e) => setChannel(Number(e.target.value))} className="h-9 w-full rounded-input border border-border bg-surface px-2 text-sm">
              <option value={0}>Left (the customer on our call recordings)</option>
              <option value={1}>Right (the agent)</option>
            </select>
          </label>
          <label className="block text-sm"><span className="mb-1 block font-medium">From (seconds, optional)</span><Input inputMode="decimal" value={start} onChange={(e) => setStart(e.target.value)} placeholder="0" /></label>
          <label className="block text-sm"><span className="mb-1 block font-medium">To (seconds, optional)</span><Input inputMode="decimal" value={end} onChange={(e) => setEnd(e.target.value)} placeholder="end of clip" /></label>
        </div>
        <fieldset className="space-y-2">
          <legend className="mb-1 text-sm font-medium">Listeners</legend>
          {engines.map((e) => (
            <label key={e.id} className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={picked.includes(e.id)} disabled={!e.available} onChange={() => toggle(e.id)} />
              <span>{e.label}</span>
              {e.paid && <StatusPill tone="warning">costs money</StatusPill>}
              {!e.available && <StatusPill tone="danger">{e.paid ? "no API key" : "not reachable"}</StatusPill>}
            </label>
          ))}
          {paid.length > 0 && <p className="text-xs text-muted">{paid.map((e) => e.label).join(", ")} sends this audio to an outside service. Runs above Rs {maxInr} are refused. You will be asked to confirm before anything is sent.</p>}
        </fieldset>
        <div className="flex flex-wrap items-center gap-3">
          <Button onClick={() => go(false)} disabled={!file || picked.length === 0 || busy} loading={busy}>Run</Button>
          <span className="text-xs text-muted">Clips up to 60 seconds. Nothing is saved to a call or the dataset.</span>
        </div>
        {confirm && (
          <div role="alert" className="flex flex-wrap items-center gap-3 rounded-card border border-warning-bg bg-warning-bg/60 p-3 text-sm text-warning-fg">
            <span>This will send the clip to Sarvam and costs about Rs {costFromMessage(confirm) ?? "a few paise"}.</span>
            <Button size="sm" variant="secondary" onClick={() => go(true)}>Send it</Button>
            <Button size="sm" variant="ghost" onClick={() => setConfirm(null)}>Cancel</Button>
          </div>
        )}
      </Card>

      {error && <ErrorState error={error} />}

      {run && (
        <div className="space-y-3">
          <p className="text-sm text-muted">
            {run.audio_s.toFixed(1)} s of audio{run.cost_inr > 0 ? `, Rs ${run.cost_inr.toFixed(2)} spent` : ", nothing spent"}.
            {run.results.length > 1 && (allAgree(run.results) ? " All listeners wrote the same words." : " The listeners wrote different words.")}
          </p>
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {run.results.map((r) => (
              <Card key={r.engine} className="space-y-2 p-4">
                <div className="flex items-center justify-between gap-2"><h3 className="font-semibold">{r.label}</h3>{r.paid && <StatusPill tone="warning">paid</StatusPill>}</div>
                {!r.ok ? <p className="text-sm text-danger-fg">{r.error}</p> : (
                  <>
                    <p lang="hi" className="min-h-[3rem] whitespace-pre-wrap text-base leading-relaxed">{r.text || <span className="text-muted">No speech heard.</span>}</p>
                    <dl className="grid grid-cols-2 gap-x-3 text-xs text-muted">
                      <dt>First partial</dt><dd className="tabular text-text">{fmtMs(r.first_partial_ms)}</dd>
                      <dt>Final</dt><dd className="tabular text-text">{fmtMs(r.final_ms)}</dd>
                    </dl>
                    {confidenceNote(r.confidence) && <p className="text-xs text-muted">{confidenceNote(r.confidence)}</p>}
                    {r.paid && <p className="text-xs text-muted">This time includes the network, so it is not comparable with a streaming listener's.</p>}
                    {(r.partials?.length ?? 0) > 0 && <Disclosure summary="Partials as they arrived" badge={r.partials!.length}><ol className="space-y-1 px-4 py-2 text-sm">{r.partials!.map((p, i) => <li key={i} lang="hi">{p}</li>)}</ol></Disclosure>}
                  </>
                )}
              </Card>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
