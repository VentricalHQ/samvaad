import { useState } from "react";
import { Link } from "react-router-dom";
import { RefreshCw } from "lucide-react";
import { Button } from "@/design-system";
import { formatInr } from "@/features/objections/model";
import { getObjectionsApi } from "@/lib/objectionsApi";

type S =
  | { s: "idle" }
  | { s: "estimating" }
  | { s: "confirm"; inr: number }
  | { s: "running" }
  | { s: "done"; n: number }
  | { s: "error"; message: string };

// "Re-analyze call": have the AI read this call for objections or questions worth adding to the library. The
// estimated cost is shown first and nothing runs until the operator confirms. Results go to the Review inbox.
export function ReanalyzeButton({ callId, onDone }: { callId: string; onDone?: () => void }) {
  const [st, setSt] = useState<S>({ s: "idle" });
  const api = getObjectionsApi();
  const fail = (e: unknown) => setSt({ s: "error", message: e instanceof Error ? e.message : String(e) });

  return (
    <div className="space-y-1.5 text-sm">
      {st.s === "idle" && (
        <Button size="sm" variant="secondary" onClick={() => { setSt({ s: "estimating" }); api.estimateAnalyze(callId).then((r) => setSt({ s: "confirm", inr: r.estimate_inr }), fail); }}>
          <RefreshCw className="h-3.5 w-3.5" />Re-analyze call
        </Button>
      )}
      {st.s === "estimating" && <Button size="sm" variant="secondary" loading disabled>Estimating cost…</Button>}
      {st.s === "confirm" && (
        <div className="flex flex-wrap items-center gap-2">
          <span>Estimated cost <span className="tabular font-medium">≈ {formatInr(st.inr)}</span>.</span>
          <Button size="sm" onClick={() => { setSt({ s: "running" }); api.analyze(callId).then((r) => { setSt({ s: "done", n: r.suggestions.length }); onDone?.(); }, fail); }}>Analyze</Button>
          <Button size="sm" variant="secondary" onClick={() => setSt({ s: "idle" })}>Cancel</Button>
        </div>
      )}
      {st.s === "running" && <Button size="sm" loading disabled>Reading the call…</Button>}
      {st.s === "done" && (
        <p role="status">
          {st.n === 0 ? "Nothing new worth adding." : `${st.n} suggestion${st.n === 1 ? "" : "s"} added.`}{" "}
          {st.n > 0 && <Link to="/review" className="font-medium text-accent underline-offset-2 hover:underline">Review the suggestions</Link>}
        </p>
      )}
      {st.s === "error" && <p role="alert" className="max-w-xs text-xs text-danger-fg">{st.message}</p>}
    </div>
  );
}
