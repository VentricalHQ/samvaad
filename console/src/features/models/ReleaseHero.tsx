import { Link } from "react-router-dom";
import { LifecycleBadge } from "@/components/LifecycleBadge";
import { StatusPill, buttonVariants } from "@/design-system";
import { cn } from "@/lib/cn";
import type { ModelSummary } from "@/lib/models";
import { dateText, pipelineStages, plainReason } from "./model";

// The selected release and the parts it shipped with, in call order. A part is a button: it opens that component's detail.
export function ReleaseHero({ model, focus, onPick, goldLeft }: { model: ModelSummary; focus: string | null; onPick: (family: string) => void; goldLeft: number | null }) {
  const name = model.family_name ?? "Samvaad";
  const reason = plainReason(model, name).text;
  return (
    <section aria-label="Release" className="mb-4 rounded-card border border-border bg-surface p-5 shadow-e-sm">
      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
        <h3 className="text-xl font-semibold leading-tight"><span className="text-samvaad">{name}</span> <span className="tabular">{model.version}</span></h3>
        {model.is_current && <StatusPill tone="success" className="normal-case">Current</StatusPill>}
        <LifecycleBadge status={model.status} />
        <span className="tabular text-xs text-subtle">{model.released_at ? "Released" : "Created"} {dateText(model.released_at ?? model.created_at)}{model.git_commit ? ` · ${model.git_commit.slice(0, 7)}` : ""}</span>
        {goldLeft != null && <Link to="/gold" className={cn(buttonVariants({ variant: "sun", size: "md" }), "ml-auto")}>Label the gold set · {goldLeft} left</Link>}
      </div>
      {reason && <p className="mt-1 text-sm text-muted">{reason}</p>}
      <ol className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-5" aria-label="Pipeline">
        {pipelineStages(model.components).map((s) => {
          const c = s.component;
          const body = (
            <>
              <span className="block text-[11px] font-semibold uppercase tracking-[0.08em] text-subtle">{s.stage}</span>
              <span className="mt-0.5 block text-sm font-semibold">{s.name}</span>
              {c ? <span className="mt-0.5 flex flex-wrap items-center gap-1.5 text-sm text-muted"><span className="tabular">{c.version}</span><LifecycleBadge status={c.status} /></span>
                : <span className="mt-0.5 block text-sm text-subtle">{s.family === "bolo" ? "not built yet" : "not in this release"}</span>}
            </>
          );
          return (
            <li key={s.family}>
              {c ? <button type="button" onClick={() => onPick(s.family)} aria-pressed={focus === s.family} className={cn("block h-full w-full rounded-input border px-3 py-2.5 text-left transition-colors hover:bg-surface-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring", focus === s.family ? "border-accent bg-accent-soft" : "border-border bg-surface")}>{body}</button>
                : <div className="h-full rounded-input border border-dashed border-border bg-surface-2 px-3 py-2.5">{body}</div>}
            </li>
          );
        })}
      </ol>
    </section>
  );
}
