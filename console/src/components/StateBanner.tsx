import type { ReactNode } from "react";
import type { LucideIcon } from "lucide-react";
import { cn } from "@/lib/cn";

// The top of a page answers two things: what is the state, and what should I do next. One sentence, one detail, one action.
export function StateBanner({ icon: Icon, title, detail, action, tone = "info" }: { icon: LucideIcon; title: ReactNode; detail?: ReactNode; action?: ReactNode; tone?: "info" | "success" | "warning" }) {
  const chip = tone === "success" ? "bg-success-bg text-success-fg" : tone === "warning" ? "bg-warning-bg text-warning-fg" : "bg-accent-soft text-accent";
  return (
    <section className="flex flex-col gap-3 rounded-card border border-border bg-surface px-5 py-4 shadow-e-sm sm:flex-row sm:items-center sm:gap-4">
      <span className={cn("flex h-10 w-10 shrink-0 items-center justify-center rounded-input", chip)}><Icon className="h-5 w-5" aria-hidden /></span>
      <div className="min-w-0 flex-1"><p className="text-md font-semibold leading-snug">{title}</p>{detail && <p className="mt-0.5 text-sm text-muted">{detail}</p>}</div>
      {action && <div className="flex shrink-0 flex-wrap items-center gap-2 sm:ml-auto">{action}</div>}
    </section>
  );
}
