import { useSyncExternalStore } from "react";
import { Check, Loader2, TriangleAlert } from "lucide-react";
import { Button } from "@/design-system";
import { api } from "@/lib/api";
import { callStart, getSnap, SLOW_MS, steps, subscribe } from "@/lib/callStart";
import { cn } from "@/lib/cn";
import { useNow } from "@/lib/useNow";

// Whether to show the starting screen: a start is in progress or has failed.
export const useStarting = () => { const s = useSyncExternalStore(subscribe, getSnap); return s.active || s.error !== null; };

// The centre of the Call page between "Start call" and the first words: the lead, what is happening now, and a way out.
// After SLOW_MS with no words, or on a failure, it says so and offers Retry.
export function StartingPanel({ audioOk }: { audioOk: boolean }) {
  const snap = useSyncExternalStore(subscribe, getSnap);
  const now = useNow(snap.active);
  const waited = snap.marks.click !== undefined ? Math.max(0, performance.now() - snap.marks.click) : 0;
  void now; // re-render each tick while waiting
  const slow = snap.active && waited > SLOW_MS;
  const failed = snap.error !== null;
  const list = steps(snap.marks, audioOk);
  const current = list.findIndex((s) => !s.done);
  const cancel = () => { callStart.cancel(); void api.stopCall().catch(() => undefined); };

  return (
    <div className="flex h-full flex-col items-center justify-center px-4 text-center" role="status" aria-live="polite">
      <p className="text-lg font-semibold">{snap.name}</p>
      <p className={cn("mt-1 flex items-center gap-2 text-md", failed ? "text-danger-fg" : "text-muted")}>
        {failed ? <TriangleAlert className="h-4 w-4" aria-hidden /> : <Loader2 className="h-4 w-4 animate-spin" aria-hidden />}
        {failed ? "The call did not start" : "Connecting…"}
      </p>
      {!failed && (
        <ol className="mt-5 space-y-3 text-left">
          {list.map((s, i) => (
            <li key={s.id} className="flex items-center gap-3 text-sm">
              <span className={cn("flex h-6 w-6 shrink-0 items-center justify-center rounded-full border text-xs font-semibold", s.done ? "border-success-fg bg-success-bg text-success-fg" : i === current ? "border-accent text-accent" : "border-border text-subtle")}>
                {s.done ? <Check className="h-3.5 w-3.5" aria-label="done" /> : i === current ? <Loader2 className="h-3.5 w-3.5 animate-spin" aria-label="in progress" /> : i + 1}
              </span>
              <span className={s.done ? "text-muted" : i === current ? "font-medium text-text" : "text-subtle"}>{s.label}</span>
            </li>
          ))}
        </ol>
      )}
      {(failed || slow) && (
        <p role="alert" className="mt-4 max-w-sm text-sm text-danger-fg">{failed ? snap.error : `This is taking longer than usual (${Math.round(waited / 1000)} s). You can keep waiting, or try again.`}</p>
      )}
      <div className="mt-5 flex gap-2">
        {(failed || slow) && snap.retry && <Button size="sm" onClick={() => snap.retry?.()}>Try again</Button>}
        <Button size="sm" variant="secondary" onClick={failed ? () => callStart.clear() : cancel}>{failed ? "Close" : "Cancel"}</Button>
      </div>
    </div>
  );
}
