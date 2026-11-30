import { Pause, Play } from "lucide-react";
import { cn } from "@/lib/cn";

export const SPEEDS = [1, 1.5, 2] as const;
export const clock = (s: number) => { const t = Math.max(0, Math.round(s)); return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, "0")}`; };

// The recording's controls, docked above the transcript (in normal flow: it takes its own space and never covers text).
// Play or pause, a scrubber with a tick where each turn starts, the time, and the speed.
export function PlayerBar({ playing, time, duration, offsets, speed, onToggle, onSeek, onSpeed }: {
  playing: boolean; time: number; duration: number; offsets: readonly number[]; speed: number;
  onToggle: () => void; onSeek: (s: number) => void; onSpeed: () => void;
}) {
  const pct = (s: number) => (duration > 0 ? Math.min(100, Math.max(0, (s / duration) * 100)) : 0);
  return (
    <div className="flex shrink-0 items-center gap-3 rounded-card border border-border bg-surface px-3 py-2 shadow-e-sm" role="group" aria-label="Recording">
      <button type="button" onClick={onToggle} aria-label={playing ? "Pause" : "Play"} className="grid h-9 w-9 shrink-0 place-items-center rounded-pill bg-accent text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
        {playing ? <Pause className="h-4 w-4" aria-hidden /> : <Play className="h-4 w-4" aria-hidden />}
      </button>
      <div className="relative min-w-0 flex-1">
        <div className="pointer-events-none absolute inset-x-0 top-1/2 h-1.5 -translate-y-1/2 rounded-pill bg-surface-2" aria-hidden>
          <div className="h-full rounded-pill bg-accent/40" style={{ width: `${pct(time)}%` }} />
          {offsets.map((o, i) => <span key={i} className="absolute top-1/2 h-3 w-px -translate-y-1/2 bg-subtle/60" style={{ left: `${pct(o)}%` }} />)}
        </div>
        <input type="range" min={0} max={Math.max(duration, 1)} step={0.1} value={Math.min(time, Math.max(duration, 1))} onChange={(e) => onSeek(Number(e.target.value))} aria-label="Position in the recording" aria-valuetext={`${clock(time)} of ${clock(duration)}`} className="relative h-6 w-full cursor-pointer appearance-none bg-transparent accent-[var(--accent)]" />
      </div>
      <span className="tabular shrink-0 text-xs text-muted" aria-live="off">{clock(time)} / {clock(duration)}</span>
      <button type="button" onClick={onSpeed} aria-label={`Speed ${speed}×, change`} className={cn("tabular h-8 shrink-0 rounded-input border border-border px-2 text-xs font-medium hover:bg-surface-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring")}>{speed}×</button>
    </div>
  );
}
