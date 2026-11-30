import { useEffect, useRef, useState } from "react";
import { FlaskConical } from "lucide-react";
import { Button, Drawer } from "@/design-system";
import { cn } from "@/lib/cn";
import type { EvalResult, ObjectionsApi } from "@/lib/objections";
import { formatInr, pct, perTypeByRecall, typeLabel } from "./model";

function Bar({ label, value }: { label: string; value: number | null }) {
  if (value === null) {
    return (
      <div className="flex items-center gap-2" title={`${label === "P" ? "Precision" : "Recall"}: not measurable, no cases`}>
        <span className="w-5 text-[11px] font-medium text-subtle">{label}</span>
        <div className="h-2 flex-1 rounded-pill bg-surface-2" />
        <span className="tabular w-10 text-right text-xs text-subtle">n/a</span>
      </div>
    );
  }
  const tone = value >= 0.85 ? "bg-success-fg" : value >= 0.7 ? "bg-warning-fg" : "bg-danger-fg";
  return (
    <div className="flex items-center gap-2" title={`${label} ${pct(value)}`}>
      <span className="w-5 text-[11px] font-medium text-subtle">{label}</span>
      <div className="h-2 flex-1 overflow-hidden rounded-pill bg-surface-2" role="meter" aria-label={label === "P" ? "Precision" : "Recall"} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(value * 100)}>
        <div className={cn("h-full", tone)} style={{ width: pct(value) }} />
      </div>
      <span className="tabular w-10 text-right text-xs text-text">{pct(value)}</span>
    </div>
  );
}

export function whenLabel(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
}

export function Results({ r }: { r: EvalResult }) {
  const rows = perTypeByRecall(r);
  return (
    <div className="space-y-6">
      <p className="text-xs text-muted">
        Ran {whenLabel(r.ran_at)} on <span className="tabular">{r.cases}</span> cases · cost <span className="tabular">{formatInr(r.cost_inr)}</span>
      </p>

      <section>
        <h3 className="mb-1 text-xs font-medium uppercase tracking-wide text-subtle">Accuracy by objection</h3>
        <p className="mb-3 text-xs text-muted">
          <strong className="font-medium text-text">P</strong>recision: when the bot says “this is a price objection”, how often it is right.{" "}
          <strong className="font-medium text-text">R</strong>ecall: how many real ones it catches. Weakest first.
        </p>
        <ul className="space-y-3">
          {rows.map((t) => (
            <li key={t.type} className="space-y-1">
              <div className="flex items-baseline justify-between gap-2">
                <span className="text-sm font-medium text-text">{typeLabel(t.type)}</span>
                <span className="tabular text-xs text-subtle">{t.n} cases · {t.fn} missed · {t.fp} wrong</span>
              </div>
              <Bar label="P" value={t.precision} />
              <Bar label="R" value={t.recall} />
            </li>
          ))}
        </ul>
      </section>

      <section>
        <h3 className="mb-2 text-xs font-medium uppercase tracking-wide text-subtle">
          Look-alike false alarms{" "}
          <span className="tabular normal-case text-text">{r.hard_negatives.false_alarms.length} of {r.hard_negatives.total}</span>
        </h3>
        {r.hard_negatives.false_alarms.length === 0 ? (
          <p className="text-sm text-muted">None. The bot left every look-alike alone.</p>
        ) : (
          <ul className="space-y-2">
            {r.hard_negatives.false_alarms.map((f, i) => (
              <li key={i} className="rounded-input border border-border px-3 py-2 text-sm">
                <p className="break-words text-text">{f.text}</p>
                <p className="mt-0.5 text-xs text-muted">taken for <span className="rounded-pill bg-danger-bg px-1.5 py-px font-medium text-danger-fg">{f.taken_for === "none" ? "none" : typeLabel(f.taken_for)}</span></p>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section>
        <h3 className="mb-2 text-xs font-medium uppercase tracking-wide text-subtle">Taken for something else</h3>
        {r.confusion.length === 0 ? (
          <p className="text-sm text-muted">No mix-ups.</p>
        ) : (
          <ul className="space-y-2">
            {[...r.confusion].sort((a, b) => b.count - a.count).map((c, i) => (
              <li key={i} className="rounded-input border border-border px-3 py-2 text-sm">
                <p className="flex flex-wrap items-center gap-1.5 text-text">
                  <span className="font-medium">{typeLabel(c.expected)}</span>
                  <span className="text-subtle" aria-hidden>→</span>
                  <span className="sr-only">was taken for</span>
                  <span className="font-medium">{c.taken_for === "none" ? "not an objection" : typeLabel(c.taken_for)}</span>
                  <span className="tabular ml-auto text-xs text-subtle">{c.count}×</span>
                </p>
                {c.examples.length > 0 && <p className="mt-0.5 break-words text-xs text-muted">e.g. “{c.examples.join("”, “")}”</p>}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

// "Run test": shows the estimated cost first, runs the eval (it can take a minute or two), and keeps
// the last run's results. The page owns `result` so the button can show a one-line summary.
export function EvalDrawer({
  api, open, onClose, result, onResult,
}: {
  api: ObjectionsApi;
  open: boolean;
  onClose: () => void;
  result: EvalResult | null;
  onResult: (r: EvalResult) => void;
}) {
  const [estimate, setEstimate] = useState<number | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const started = useRef(0);

  useEffect(() => {
    if (!open) return;
    setEstimate(null);
    setError(null);
    api.estimateEval().then((r) => setEstimate(r.estimate_inr), (e: Error) => setError(e.message));
  }, [open, api]);

  // Elapsed seconds while a run is in flight.
  const [secs, setSecs] = useState(0);
  useEffect(() => {
    if (!running) return;
    started.current = Date.now();
    setSecs(0);
    const t = setInterval(() => setSecs(Math.round((Date.now() - started.current) / 1000)), 1000);
    return () => clearInterval(t);
  }, [running]);

  const run = async () => {
    setRunning(true);
    setError(null);
    try {
      onResult(await api.runEval());
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setRunning(false);
    }
  };

  return (
    <Drawer open={open} width="lg" title="Test the library" description="How well the bot tells these objections apart" onClose={onClose}>
      <div className="space-y-6">
        <div className="rounded-card border border-border bg-surface-2/50 p-4">
          <p className="text-sm text-text">
            Runs every example and look-alike through the bot’s interpreter.{" "}
            <span aria-live="polite">
              Estimated cost: <span className="tabular font-medium">{estimate === null ? (error ? "unavailable" : "…") : `≈ ${formatInr(estimate)}`}</span>
            </span>
            . It can take a minute or two.
          </p>
          <div className="mt-3 flex flex-wrap items-center gap-3">
            <Button loading={running} disabled={estimate === null} onClick={() => void run()}>
              <FlaskConical className="h-4 w-4" />
              {result ? "Run again" : "Run test"}
            </Button>
            {running && <span className="tabular text-xs text-muted" role="status">Running… {secs}s</span>}
          </div>
          {error && <p role="alert" className="mt-2 text-xs text-danger-fg">{error}</p>}
        </div>
        {result ? <Results r={result} /> : <p className="text-sm text-muted">No test has been run yet.</p>}
      </div>
    </Drawer>
  );
}
