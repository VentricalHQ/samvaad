import { cn } from "@/lib/cn";

// A labelled on/off switch.
export function Switch({ on, onChange, label, hint }: { on: boolean; onChange: (v: boolean) => void; label: string; hint?: string }) {
  return (
    <button type="button" role="switch" aria-checked={on} onClick={() => onChange(!on)} className="inline-flex items-center gap-2.5 rounded-pill py-1 pr-1 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
      <span aria-hidden className={cn("relative h-6 w-11 shrink-0 rounded-pill border border-border transition-colors", on ? "bg-accent" : "bg-surface-2")}>
        <span className={cn("absolute top-0.5 h-[18px] w-[18px] rounded-full bg-surface shadow-e-sm transition-all", on ? "left-[22px]" : "left-0.5")} />
      </span>
      <span>{label}</span>
      {hint && <span className="tabular text-xs text-subtle">{hint}</span>}
    </button>
  );
}
