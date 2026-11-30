import { createContext, useContext, useEffect, useRef, useState } from "react";
import { Loader2, Play, Square } from "lucide-react";
import { cn } from "@/lib/cn";
import type { Preview, ScriptApi } from "@/lib/script";
import { chipOf, splitPlaceholders } from "./model";

// Text with {placeholders} marked.
// Whose voice the script is read in: Pari (feminine), Rohit (masculine) or both words of each gender slot.
export type SlotView = "both" | "f" | "m";
export const SlotViewContext = createContext<SlotView>("both");

export function PlaceholderText({ text, className }: { text: string; className?: string }) {
  const view = useContext(SlotViewContext);
  return (
    <span className={className}>
      {splitPlaceholders(text).map((p, i) => p.slot
        ? view === "both"
          ? <span key={i} className="rounded-sm bg-warning-bg px-1 text-[0.95em] text-warning-fg" title="Gender slot: feminine / masculine">{p.slot[0]} / {p.slot[1]}</span>
          : <span key={i} className="rounded-sm bg-warning-bg/60 px-0.5">{p.slot[view === "f" ? 0 : 1]}</span>
        : p.ph
          ? <code key={i} className="rounded-sm bg-info-bg px-1 font-mono text-[0.9em] text-info-fg">{p.text}</code>
          : <span key={i}>{p.text}</span>)}
    </span>
  );
}

// "Show as": both words of each gender slot, or the line as Pari or Rohit says it.
export function SlotToggle({ value, onChange }: { value: SlotView; onChange: (v: SlotView) => void }) {
  const opts: [SlotView, string][] = [["both", "Both"], ["f", "Pari"], ["m", "Rohit"]];
  return (
    <div role="group" aria-label="Read gender slots as" className="inline-flex items-center gap-1 text-xs text-muted">
      <span>Gender words</span>
      {opts.map(([v, label]) => <button key={v} type="button" aria-pressed={value === v} onClick={() => onChange(v)} className={cn("rounded-pill px-2 py-0.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring", value === v ? "bg-accent-soft font-medium text-accent" : "hover:text-text")}>{label}</button>)}
    </div>
  );
}

export function Chip({ label, tone }: { label: string; tone: "danger" | "warning" }) {
  return <span className={cn("rounded-pill px-2 py-0.5 text-xs font-medium", tone === "danger" ? "bg-danger-bg text-danger-fg" : "bg-warning-bg text-warning-fg")}>{label}</span>;
}

// One chip per reason, with the sentence beside it: the same chips as Review.
export function Reasons({ reasons: all }: { reasons: string[] }) {
  const reasons = [...new Set(all)]; // the browser and the server can both say the same thing
  if (!reasons.length) return null;
  return (
    <ul className="mt-1.5 space-y-1" role="alert">
      {reasons.map((r) => {
        const c = chipOf(r);
        const short = r.length > 160 ? `${r.slice(0, 157)}…` : r; // a server error can be a long dump: the full text is on hover
        return <li key={r} className="flex flex-wrap items-start gap-2 text-xs text-muted"><Chip {...c} /><span className="min-w-0 flex-1 break-words pt-0.5" title={short === r ? undefined : r}>{short}</span></li>;
      })}
    </ul>
  );
}

let current: { stop: () => void; reset: () => void } | null = null;

// ▶ Plays a spoken preview; only one at a time.
export function PlayButton({ api, text, tone }: { api: ScriptApi; text: string; tone?: string }) {
  const [state, setState] = useState<"idle" | "loading" | "playing" | "failed">("idle");
  const [why, setWhy] = useState("Preview is not available");
  const live = useRef(true);
  const me = useRef<Preview | null>(null);
  useEffect(() => { live.current = true; return () => { live.current = false; me.current?.stop(); }; }, []); // set again on mount: StrictMode runs the cleanup once

  const toggle = () => {
    if (state === "playing" || state === "loading") { me.current?.stop(); setState("idle"); return; }
    current?.stop();
    current?.reset();
    setState("loading");
    const p = api.preview(text, tone);
    me.current = p;
    current = { stop: () => p.stop(), reset: () => live.current && setState("idle") };
    setState("playing");
    p.ended.then(() => live.current && setState("idle"), (e: Error) => { if (!live.current) return; setWhy(e.message || "Preview is not available"); setState("failed"); });
  };
  const label = state === "failed" ? why : state === "playing" ? "Stop" : "Play this line";
  return (
    <button type="button" onClick={toggle} aria-label={label} title={label} className={cn("inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-input hover:bg-accent-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring", state === "failed" ? "text-danger-fg" : "text-accent")}>
      {state === "loading" ? <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden /> : state === "playing" ? <Square className="h-3.5 w-3.5" aria-hidden /> : <Play className="h-3.5 w-3.5" aria-hidden />}
    </button>
  );
}
