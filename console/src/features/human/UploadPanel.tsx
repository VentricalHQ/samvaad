import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { Check, Loader2, Lock, Upload, X } from "lucide-react";
import { DeleteInline } from "@/components/DeleteInline";
import { Button, Card, StatusPill } from "@/design-system";
import { useCall } from "@/features/call/CallProvider";
import { cn } from "@/lib/cn";
import { formatTime } from "@/lib/format";
import { getHumanCallsApi } from "@/lib/humanCallsApi";
import type { HcEstimate, HcItem } from "@/lib/humanCalls";
import { formatInr } from "../objections/model";
import { formatDuration } from "../history/model";
import { ACCEPT, applyEvent, checkFile, formatSize, humanOutcome, isTerminal, statusLabel, stepOf, STEPS, stripExt, toEpochSeconds } from "./model";

type Est = { s: "idle" } | { s: "loading" } | { s: "ready"; est: HcEstimate } | { s: "error"; message: string };

// The four steps a call goes through, with where this one is.
function Progress({ item }: { item: HcItem }) {
  const at = stepOf(item.status);
  if (item.status === "failed") return <p role="alert" className="text-xs text-danger-fg">Failed{item.error ? `: ${item.error}` : ""}</p>;
  return (
    <ol className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs" aria-label={`Progress: ${statusLabel(item.status)}`}>
      {STEPS.map((s, i) => (
        <li key={s} className={cn("flex items-center gap-1.5", i < at ? "text-success-fg" : i === at ? "font-medium text-text" : "text-subtle")}>
          {i < at || item.status === "done" ? <Check className="h-3.5 w-3.5" aria-hidden /> : i === at ? <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden /> : <span className="h-2 w-2 rounded-full bg-border" aria-hidden />}
          {statusLabel(s)}
        </li>
      ))}
    </ol>
  );
}

// "Upload a human call": a human tele-caller's recording, read for objections, questions and what worked. It shows the
// length and the estimated cost BEFORE anything is uploaded, then follows the job through its steps.
export function UploadPanel({ open, onOpenChange, onLearned }: { open: boolean; onOpenChange: (open: boolean) => void; onLearned?: () => void }) {
  const api = useMemo(() => getHumanCallsApi(), []);
  const { humanCalls } = useCall();
  const [items, setItems] = useState<HcItem[] | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [est, setEst] = useState<Est>({ s: "idle" });
  const [error, setError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [dragging, setDragging] = useState(false);
  const picker = useRef<HTMLInputElement>(null);
  const announced = useRef(new Set<string>());

  const load = useCallback(() => { api.list().then(setItems, () => setItems((x) => x ?? [])); }, [api]);
  useEffect(load, [load]);

  // Follow each upload: the event moves a row at once, a reload gets the full picture when it finishes.
  useEffect(() => {
    setItems((list) => list && list.map((it) => { const ev = humanCalls[it.id]; return ev ? applyEvent(it, ev) : it; }));
    if (Object.values(humanCalls).some((e) => isTerminal(e.status))) load();
  }, [humanCalls, load]);
  // ...and polling covers a missed event.
  const busy = items?.some((i) => !isTerminal(i.status)) ?? false;
  useEffect(() => {
    if (!busy) return;
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, [busy, load]);
  // New lessons from a finished call: tell the page so its list and badge refresh.
  useEffect(() => {
    for (const it of items ?? []) if (it.status === "done" && it.suggestions > 0 && !announced.current.has(it.id)) { announced.current.add(it.id); onLearned?.(); }
  }, [items, onLearned]);

  const choose = (f: File | undefined) => {
    setError(null);
    setEst({ s: "idle" });
    if (!f) return;
    const problem = checkFile(f);
    if (problem) { setFile(null); setError(problem); return; }
    setFile(f);
    onOpenChange(true);
    setEst({ s: "loading" });
    api.estimate(f).then((e) => setEst({ s: "ready", est: e }), (e: Error) => setEst({ s: "error", message: e.message }));
  };

  const reset = () => { setFile(null); setEst({ s: "idle" }); setError(null); if (picker.current) picker.current.value = ""; };
  const upload = async () => {
    if (!file) return;
    setUploading(true);
    setError(null);
    try {
      const rec = await api.upload(file);
      setItems((list) => [{ id: rec.id, filename: rec.filename, status: rec.status, created_at: rec.created_at, duration_s: rec.duration_s, estimate_inr: rec.estimate_inr, cost_inr: null, suggestions: 0, outcome: null, error: null }, ...(list ?? [])]);
      reset();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setUploading(false);
    }
  };

  const recent = (items ?? []).slice(0, 5);
  const running = (items ?? []).filter((i) => !isTerminal(i.status));

  // Closed: nothing at all, or just a thin line while an upload is being read.
  if (!open) {
    if (running.length === 0) return null;
    return (
      <div role="status" className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-input border border-border bg-surface-2/50 px-3 py-2 text-xs">
        <Loader2 className="h-3.5 w-3.5 animate-spin text-accent" aria-hidden />
        <span className="min-w-0 truncate font-medium text-text" title={running[0].filename}>{stripExt(running[0].filename)}</span>
        <span className="text-muted">{statusLabel(running[0].status)}{running.length > 1 ? ` · ${running.length - 1} more` : ""}</span>
        <button type="button" onClick={() => onOpenChange(true)} className="ml-auto font-medium text-accent underline-offset-2 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">Details</button>
      </div>
    );
  }

  return (
    <Card className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="text-sm font-semibold text-text">Upload a human call</h2>
          <p className="mt-0.5 max-w-prose text-xs text-muted">Learn from a recording of a human tele-caller: the objections customers raised, how the caller handled them, and what to copy.</p>
        </div>
        <Button size="sm" variant="ghost" onClick={() => onOpenChange(false)}><X className="h-3.5 w-3.5" />Close</Button>
      </div>

      {(
        <div className="space-y-3">
          <label
            onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
            onDragLeave={() => setDragging(false)}
            onDrop={(e) => { e.preventDefault(); setDragging(false); choose(e.dataTransfer.files?.[0]); }}
            className={cn("flex cursor-pointer flex-col items-center gap-1.5 rounded-card border-2 border-dashed px-4 py-8 text-center transition-colors focus-within:ring-2 focus-within:ring-ring", dragging ? "border-accent bg-accent-soft" : "border-border hover:bg-surface-2")}
          >
            <Upload className="h-6 w-6 text-subtle" aria-hidden />
            <span className="text-sm font-medium text-text">Drop a recording here, or choose a file</span>
            <span className="text-xs text-muted">mp3, wav or m4a, up to 20 minutes</span>
            <input ref={picker} type="file" accept={ACCEPT} className="sr-only" aria-label="Choose a recording to upload" onChange={(e) => choose(e.target.files?.[0])} />
          </label>

          {file && (
            <div className="space-y-2 rounded-input border border-border bg-surface-2/40 p-3 text-sm" aria-live="polite">
              <p className="break-words font-medium text-text">{file.name} <span className="font-normal text-subtle">· {formatSize(file.size)}</span></p>
              {est.s === "loading" && <p className="text-muted">Checking the length and the cost…</p>}
              {est.s === "ready" && (
                <p className="text-text">
                  Length <span className="tabular font-medium">{formatDuration(Math.round(est.est.duration_s))}</span> · Estimated cost{" "}
                  <span className="tabular font-medium">≈ {formatInr(est.est.estimate_inr)}</span>
                  <span className="text-muted"> (speech-to-text and the AI review). Nothing is spent until you upload.</span>
                </p>
              )}
              {est.s === "error" && <p role="alert" className="text-danger-fg">{est.message}</p>}
              <div className="flex gap-2">
                <Button size="sm" loading={uploading} disabled={est.s !== "ready"} onClick={() => void upload()}>Upload</Button>
                <Button size="sm" variant="secondary" disabled={uploading} onClick={reset}><X className="h-3.5 w-3.5" />Cancel</Button>
              </div>
            </div>
          )}
          {error && <p role="alert" className="text-sm text-danger-fg">{error}</p>}
          <p className="flex items-center gap-1.5 text-xs text-muted"><Lock className="h-3.5 w-3.5 shrink-0" aria-hidden />The recording is stored on our server only; delete it anytime.</p>
        </div>
      )}

      {recent.length > 0 && (
        <ul className="divide-y divide-border border-t border-border">
          {recent.map((it) => (
            <li key={it.id} className="space-y-1.5 py-3">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                <span className="min-w-0 flex-1 truncate text-sm font-medium text-text" title={it.filename}>{stripExt(it.filename)}</span>
                <StatusPill tone="info" className="normal-case">Human</StatusPill>
                {it.status === "done" && it.outcome && <StatusPill tone={humanOutcome(it.outcome).tone} className="normal-case">{humanOutcome(it.outcome).label}</StatusPill>}
                <span className="tabular text-xs text-subtle">{formatDuration(it.duration_s != null ? Math.round(it.duration_s) : null)} · {formatTime(toEpochSeconds(it.created_at))}</span>
              </div>
              <Progress item={it} />
              {it.status === "done" && (
                <p className="text-xs text-muted">
                  {it.suggestions > 0 ? <><span className="font-medium text-text">{it.suggestions}</span> new lesson{it.suggestions === 1 ? "" : "s"} for you to review below. </> : "Nothing new to learn from this one. "}
                  <Link to={`/history/${encodeURIComponent(it.id)}`} className="font-medium text-accent underline-offset-2 hover:underline">Open the call</Link>
                </p>
              )}
              {isTerminal(it.status) && (
                <DeleteInline label="Delete call" explain="Delete this recording and everything learned from it? Lessons still waiting for approval go too; ones you approved stay." onConfirm={async () => { await api.remove(it.id); setItems((l) => (l ? l.filter((x) => x.id !== it.id) : l)); onLearned?.(); }} />
              )}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
