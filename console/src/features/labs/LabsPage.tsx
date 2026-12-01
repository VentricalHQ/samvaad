import { useCallback, useEffect, useState } from "react";
import { PageContainer } from "@/components/PageContainer";
import { PageHeader } from "@/components/PageHeader";
import { Card, ErrorState, Skeleton, StatusPill } from "@/design-system";
import { cn } from "@/lib/cn";
import { type LabsIndex, labsApi } from "@/lib/labs";
import { ChooseLab } from "./ChooseLab";
import { ListenLab } from "./ListenLab";
import { PipelineLab } from "./PipelineLab";
import { UnderstandLab } from "./UnderstandLab";
import { WriteLab } from "./WriteLab";

// Labs: try one model at a time, or several side by side, without touching a call. Each lab reads and runs; none of them saves anything.
export function LabsPage() {
  const [index, setIndex] = useState<LabsIndex | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [open, setOpen] = useState("pipeline");
  const load = useCallback(() => { setError(null); labsApi.index().then(setIndex, (e: Error) => setError(e)); }, []);
  useEffect(load, [load]);

  const current = index?.labs.find((l) => l.id === open);
  return (
    <PageContainer className="w-full">
      <PageHeader title="Labs" description="Try a model on its own, or several side by side. Nothing here changes a call, the dataset or the models." />
      {error && <ErrorState error={error} onRetry={load} />}
      {!index && !error && <Skeleton className="h-40 w-full" />}
      {index && (
        <>
          <nav aria-label="Labs" className="mb-4 flex flex-wrap gap-2">
            {index.labs.map((l) => (
              <button key={l.id} type="button" onClick={() => setOpen(l.id)} aria-current={open === l.id ? "page" : undefined}
                className={cn("rounded-input border px-3 py-1.5 text-sm font-medium transition-colors", open === l.id ? "border-accent bg-accent-soft text-accent" : "border-border bg-surface text-muted hover:bg-surface-2 hover:text-text")}>
                {l.title}{l.status === "planned" && <span className="ml-1.5 text-xs font-normal text-subtle">soon</span>}
              </button>
            ))}
          </nav>
          {current && (
            <section aria-label={current.title} className="space-y-3">
              <div className="flex items-center gap-2"><h3 className="text-base font-semibold">{current.title}</h3><span className="text-sm text-muted">{current.component}</span>{current.status === "planned" && <StatusPill tone="neutral">planned</StatusPill>}</div>
              {current.id === "listen" && current.engines ? <ListenLab engines={current.engines} maxInr={index.max_inr} /> : current.id === "understand" && current.status === "ready" ? <UnderstandLab lab={current} /> : current.id === "pipeline" && current.status === "ready" ? <PipelineLab lab={current} /> : current.id === "choose" && current.status === "ready" ? <ChooseLab lab={current} /> : current.id === "write" && current.status === "ready" ? <WriteLab lab={current} /> : (
                <Card className="p-4 text-sm text-muted">This lab is planned. It will let you try {current.component} on its own, and in a chain with the others.</Card>
              )}
            </section>
          )}
        </>
      )}
    </PageContainer>
  );
}
