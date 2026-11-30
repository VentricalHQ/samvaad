import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Loader2 } from "lucide-react";
import { getDatasetApi } from "@/lib/datasetApi";
import type { Pipeline } from "@/lib/dataset";

// "Transcription: batch 1 · 39/70" while a dataset run is going, linking to the pipeline panel. Nothing when there is no run or the server is silent.
export function PipelinePill() {
  const api = useMemo(getDatasetApi, []);
  const [p, setP] = useState<Pipeline | null>(null);
  useEffect(() => {
    let ok = true;
    const load = () => api.pipeline().then((x) => ok && setP(x), () => undefined);
    void load();
    const t = setInterval(load, 10000);
    return () => { ok = false; clearInterval(t); };
  }, [api]);
  if (!p?.active) return null;
  const cur = p.batches.find((b) => String(b.batch) === String(p.batch));
  const text = cur && cur.total != null ? `batch ${p.batch} · ${cur.transcribed ?? 0}/${cur.total}` : `${p.transcribed ?? p.done}/${p.total}`;
  return (
    <Link to="/dataset" title="Open the pipeline" className="inline-flex items-center gap-1.5 rounded-pill border border-border bg-surface px-2.5 py-1 text-xs hover:bg-surface-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
      <Loader2 className="h-3.5 w-3.5 animate-spin text-muted" aria-hidden /><span className="text-muted">Transcription</span><span className="tabular font-medium">{text}</span>
    </Link>
  );
}
