import { useEffect, useState } from "react";
import { Lightbulb, X } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { useCall, type LearningNote } from "@/features/call/CallProvider";

// "N new suggestions from the last call", linking to the Review inbox. Shown when a call has been analysed
// and found something worth learning; it clears itself after a while.
export function ToastHost() {
  const { lastLearning } = useCall();
  const navigate = useNavigate();
  const [shown, setShown] = useState<LearningNote | null>(null);

  useEffect(() => {
    if (lastLearning && lastLearning.suggestions > 0) setShown(lastLearning);
  }, [lastLearning]);

  useEffect(() => {
    if (!shown) return;
    const t = setTimeout(() => setShown(null), 14000);
    return () => clearTimeout(t);
  }, [shown]);

  if (!shown) return null;
  const n = shown.suggestions;
  return (
    <div role="status" aria-live="polite" className="fixed bottom-4 right-4 z-[60] flex w-[min(24rem,calc(100vw-2rem))] items-start gap-3 rounded-card border border-border bg-surface p-4 shadow-e-lg">
      <Lightbulb className="mt-0.5 h-5 w-5 shrink-0 text-accent" aria-hidden />
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium text-text">{n} new suggestion{n === 1 ? "" : "s"} from the last call</p>
        <p className="mt-0.5 text-xs text-muted">Worth a look before the next call.</p>
        <button
          type="button"
          onClick={() => { setShown(null); navigate("/review"); }}
          className="mt-2 text-sm font-medium text-accent underline-offset-2 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          Review the suggestions
        </button>
      </div>
      <button type="button" aria-label="Dismiss" onClick={() => setShown(null)} className="rounded-md p-1 text-subtle hover:bg-surface-2 hover:text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
        <X className="h-4 w-4" />
      </button>
    </div>
  );
}
