import { Fragment, useCallback, useEffect, useRef, useState } from "react";
import { Button, Card, ErrorState, Input, Skeleton, StatusPill } from "@/design-system";
import { cn } from "@/lib/cn";
import { type PipelineStart, type PipelineTurn, type StageResult, labsApi } from "@/lib/labs";
import { MAX_RECORD_MS, type MicRecording, micAvailable, micProblem, startRecording } from "@/lib/micRecorder";
import { fmtElapsed } from "@/lib/wav";
import { fmtMs, PIPELINE_STAGES, STATUS_LABEL, stageTone, timeShares } from "./model";

const BAR = ["bg-accent", "bg-sun", "bg-success-fg", "bg-warning-fg", "bg-danger-fg", "bg-muted"];

// Pipeline: say or type one customer line and watch it pass through every stage of the agent, one conversation turn at a time. The call lives only in memory.
export function PipelineLab() {
  const [call, setCall] = useState<PipelineStart | null>(null);
  const [script, setScript] = useState("");
  const [turns, setTurns] = useState<PipelineTurn[]>([]);
  const [text, setText] = useState("");
  const [writer, setWriter] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Error | null>(null);
  const [recording, setRecording] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const rec = useRef<MicRecording | null>(null);
  const sid = useRef<string | null>(null);

  const begin = useCallback((s?: string) => {
    if (sid.current) void labsApi.pipelineEnd(sid.current).catch(() => undefined);
    sid.current = null; setCall(null); setTurns([]); setError(null);
    labsApi.pipelineStart(s).then((c) => { sid.current = c.session_id; setCall(c); setScript(c.script); }, (e: Error) => setError(e));
  }, []);
  useEffect(() => { begin(); return () => { rec.current?.cancel(); if (sid.current) void labsApi.pipelineEnd(sid.current).catch(() => undefined); }; }, [begin]);

  const send = (input: { text?: string; file?: File }) => {
    if (!call || busy) return;
    setBusy(true); setError(null);
    labsApi.pipelineTurn(call.session_id, { ...input, writer })
      .then((t) => { setTurns((p) => [...p, t]); setText(""); }, (e: Error) => setError(e))
      .finally(() => setBusy(false));
  };
  const talk = async () => {
    setError(null);
    try { rec.current = await startRecording(setElapsed, () => void stop()); setRecording(true); } catch (e) { setError(new Error(micProblem(e))); }
  };
  const stop = async () => {
    const r = rec.current;
    if (!r) return;
    rec.current = null; setRecording(false);
    try { send({ file: await r.stop() }); } catch (e) { setError(new Error(micProblem(e))); }
  };

  const last = turns[turns.length - 1];
  const byId = new Map((last?.stages ?? []).map((s) => [s.id, s]));
  const shares = last ? timeShares(last.stages) : [];
  const ended = last?.call.ended ?? false;

  return (
    <div className="space-y-4">
      <Card className="flex flex-wrap items-end gap-4 p-4">
        <label className="block text-sm"><span className="mb-1 block font-medium">Script</span>
          <select value={script} disabled={!call || turns.length > 0} onChange={(e) => begin(e.target.value)} className="h-9 min-w-[10rem] rounded-input border border-border bg-surface px-2 text-sm">
            {(call?.scripts ?? [script]).map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
        </label>
        <label className="flex items-center gap-2 pb-2 text-sm"><input type="checkbox" checked={writer} onChange={(e) => setWriter(e.target.checked)} />Let Likho write the reply</label>
        <Button variant="secondary" onClick={() => begin(script)} disabled={busy}>New call</Button>
        <p className="pb-2 text-xs text-muted">One call, kept only in memory. Nothing is saved to a call record or the dataset.</p>
      </Card>

      {error && <ErrorState error={error} />}
      {!call && !error && <Skeleton className="h-40 w-full" />}

      {call && (
        <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_22rem]">
          <div>
            {shares.length > 0 && (
              <div className="mb-3">
                <div className="flex h-3 overflow-hidden rounded-full bg-surface-2" role="img" aria-label="Where the time went">
                  {shares.map((s, i) => <span key={s.id} title={`${s.id}: ${fmtMs(s.ms)}`} className={cn("h-3", BAR[i % BAR.length])} style={{ width: `${s.pct}%` }} />)}
                </div>
                <p className="mt-1 text-xs text-muted">{fmtMs(last!.total_ms)} in all · {shares.map((s) => `${s.id} ${fmtMs(s.ms)}`).join(" · ")}</p>
              </div>
            )}
            <ol className="space-y-0">
              {PIPELINE_STAGES.map((spec, i) => {
                const r: StageResult | undefined = byId.get(spec.id);
                const status = r?.status ?? (spec.id === "speak" ? "planned" : null);
                return (
                  <li key={spec.id} className="relative flex gap-3 pb-3">
                    {i < PIPELINE_STAGES.length - 1 && <span aria-hidden className="absolute left-[15px] top-8 h-[calc(100%-1.25rem)] w-px bg-border" />}
                    <span aria-hidden className={cn("z-10 mt-1 flex h-8 w-8 shrink-0 items-center justify-center rounded-full border text-sm font-semibold", r ? "border-accent bg-accent-soft text-accent" : "border-border bg-surface text-muted")}>{i + 1}</span>
                    <Card className={cn("min-w-0 flex-1 space-y-1.5 p-3", !r && "opacity-80")}>
                      <div className="flex flex-wrap items-center gap-2">
                        <h3 className="font-semibold">{spec.title}</h3>
                        <span className="text-xs text-muted">{spec.component}</span>
                        {status && <StatusPill tone={stageTone(status)} className="normal-case">{STATUS_LABEL[status]}</StatusPill>}
                        {r?.ms != null && <span className="tabular ml-auto text-xs text-muted">{fmtMs(r.ms)}</span>}
                      </div>
                      <p className="text-sm text-muted">{spec.role}</p>
                      <p className="text-xs text-subtle">In: {spec.takes} → Out: {spec.gives}</p>
                      {r && <p lang="hi" className="pt-1 text-sm font-medium">{r.summary}</p>}
                      {r && Object.keys(r.detail).length > 0 && (
                        <dl className="grid grid-cols-[8rem_1fr] gap-x-3 gap-y-0.5 text-xs">
                          {Object.entries(r.detail).filter(([, v]) => v !== null && v !== "").map(([k, v]) => <Fragment key={k}><dt className="text-muted">{k.replace(/_/g, " ")}</dt><dd lang="hi" className="break-words">{String(v)}</dd></Fragment>)}
                        </dl>
                      )}
                      {r?.note && <p className="text-xs text-warning-fg">{r.note}</p>}
                    </Card>
                  </li>
                );
              })}
            </ol>
          </div>

          <aside className="space-y-3 lg:sticky lg:top-4 lg:self-start">
            <Card className="space-y-3 p-4">
              <h3 className="font-semibold">The call</h3>
              <div className="max-h-72 space-y-2 overflow-y-auto text-sm" aria-live="polite">
                {call.opening && <p><span className="text-xs text-muted">Agent · opening</span><br /><span lang="hi">{call.opening}</span></p>}
                {turns.length === 0 && <p className="text-muted">Now say or type what the customer answers.</p>}
                {turns.map((t, i) => (
                  <div key={i} className="space-y-1">
                    <p><span className="text-xs text-muted">Customer</span><br /><span lang="hi">{t.text}</span></p>
                    <p><span className="text-xs text-muted">Agent{t.spoken_line ? ` · ${t.spoken_line}` : ""}</span><br /><span lang="hi">{t.reply ?? <span className="text-muted">nothing to say</span>}</span></p>
                  </div>
                ))}
              </div>
              {last && <p className="text-xs text-muted">{ended ? `The call ended${last.call.outcome ? `: ${last.call.outcome}` : ""}.` : `Stage: ${last.call.stage_after ?? "unknown"}.`}</p>}
              <form onSubmit={(e) => { e.preventDefault(); if (text.trim()) send({ text: text.trim() }); }} className="space-y-2">
                <Input value={text} onChange={(e) => setText(e.target.value)} disabled={busy || ended || recording} lang="hi" placeholder="Type what the customer says" maxLength={500} aria-label="Customer line" />
                <div className="flex flex-wrap items-center gap-2">
                  <Button type="submit" disabled={!text.trim() || busy || ended || recording} loading={busy}>Send</Button>
                  {micAvailable() && (!recording
                    ? <Button type="button" variant="secondary" onClick={() => void talk()} disabled={busy || ended}>Speak</Button>
                    : <Button type="button" variant="danger" onClick={() => void stop()}>Stop · {fmtElapsed(elapsed)}</Button>)}
                  {recording && <span className="text-xs text-muted">stops at {fmtElapsed(MAX_RECORD_MS)}</span>}
                </div>
              </form>
            </Card>
          </aside>
        </div>
      )}
    </div>
  );
}
