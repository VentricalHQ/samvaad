import { useEffect, useRef, useState } from "react";
import { Loader2, Play, Square } from "lucide-react";
import { fetchSamples, NO_SAMPLE } from "@/lib/personas";

// Plays two or three short lines already recorded for this persona, one after the other, so the operator can hear the voice before a call.
// Costs nothing: the server only offers recordings that exist. A persona with none says so.
export function HearVoice({ persona, name }: { persona: string; name: string }) {
  const [state, setState] = useState<"idle" | "loading" | "playing" | "none" | "error">("idle");
  const audio = useRef<HTMLAudioElement | null>(null);
  const run = useRef(0); // each press is a run; a stale one stops when it sees it has been replaced

  const stop = () => { run.current++; audio.current?.pause(); audio.current = null; setState("idle"); };
  useEffect(() => { stop(); return () => { run.current++; audio.current?.pause(); }; }, [persona]); // eslint-disable-line react-hooks/exhaustive-deps

  const play = async () => {
    const me = ++run.current;
    setState("loading");
    try {
      const samples = await fetchSamples(persona);
      if (me !== run.current) return;
      if (samples.length === 0) { setState("none"); return; }
      setState("playing");
      for (const s of samples) {
        if (me !== run.current) return;
        const a = new Audio(s.url);
        audio.current = a;
        await new Promise<void>((resolve, reject) => { a.onended = () => resolve(); a.onerror = () => reject(new Error("The sample could not be played")); void a.play().catch(reject); });
      }
      if (me === run.current) setState("idle");
    } catch {
      if (me === run.current) setState("error");
    }
  };

  const busy = state === "loading";
  return (
    <span className="inline-flex items-center gap-2">
      <button type="button" disabled={busy} onClick={state === "playing" ? stop : () => void play()} aria-label={state === "playing" ? `Stop ${name}'s voice` : `Hear ${name}'s voice`} title={state === "playing" ? "Stop" : `Hear ${name}'s voice (recorded lines, no cost)`}
        className="inline-flex h-8 items-center gap-1.5 rounded-input border border-border bg-surface px-2.5 text-sm text-text transition-colors hover:bg-surface-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60 disabled:opacity-50">
        {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden /> : state === "playing" ? <Square className="h-3.5 w-3.5" aria-hidden /> : <Play className="h-3.5 w-3.5" aria-hidden />}
        {state === "playing" ? "Stop" : "Hear voice"}
      </button>
      {state === "none" && <span role="status" className="text-xs text-muted">{NO_SAMPLE}</span>}
      {state === "error" && <span role="alert" className="text-xs text-danger-fg">Could not play the sample</span>}
    </span>
  );
}
