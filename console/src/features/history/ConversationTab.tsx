import { useEffect, useMemo, useRef, useState } from "react";
import { Conversation } from "@/components/Conversation";
import { type Judgement, judgements } from "@/lib/judgement";
import type { Turn } from "@/lib/types";
import { currentTurnIndex } from "./model";
import { PlayerBar, SPEEDS } from "./PlayerBar";

// The transcript under a docked player bar. The bar takes its own space at the top; the transcript scrolls below it (on a desktop,
// on its own). Click any line to play the recording from it; while it plays the line being spoken is ringed and kept in view. Offsets are each turn's time minus the call's start, so they are close, not exact.
export function ConversationTab({
  turns, offsets, audioUrl, callKey, turn, persona, speakerLabels, onCorrect,
}: {
  turns: Turn[]; // the transcript, each with its index
  offsets: number[]; // seconds into the recording at which each turn starts
  audioUrl: string;
  callKey: string; // changes when another call is shown
  turn: number | null; // a turn to bring into view and mark
  persona?: string;
  speakerLabels?: { bot: string; customer: string };
  onCorrect?: (t: Turn, j: Judgement | null) => void;
}) {
  const judged = useMemo(() => judgements(turns), [turns]);
  const audio = useRef<HTMLAudioElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const [playing, setPlaying] = useState<number | null>(null);
  const [isPlaying, setIsPlaying] = useState(false);
  const [time, setTime] = useState(0);
  const [length, setLength] = useState(0);
  const [speed, setSpeed] = useState<number>(1);
  const [noAudio, setNoAudio] = useState(false);
  useEffect(() => { setNoAudio(false); setPlaying(null); setIsPlaying(false); setTime(0); setLength(0); }, [callKey]);

  // Scroll only the transcript box (scrollIntoView would also move every scrollable ancestor).
  const show = (i: number, centre: boolean, smooth: boolean) => {
    const b = box.current, el = b?.querySelector<HTMLElement>(`[data-turn-index="${i}"]`);
    if (!b || !el) return;
    const top = el.getBoundingClientRect().top - b.getBoundingClientRect().top + b.scrollTop, bottom = top + el.offsetHeight;
    const behavior = smooth ? "smooth" : "auto";
    if (centre) b.scrollTo({ top: top - (b.clientHeight - el.offsetHeight) / 2, behavior });
    else if (top < b.scrollTop) b.scrollTo({ top: top - 8, behavior });
    else if (bottom > b.scrollTop + b.clientHeight) b.scrollTo({ top: bottom - b.clientHeight + 8, behavior });
  };

  // Opened at a turn (a link from the objections inbox): bring it into view.
  useEffect(() => {
    if (turn == null) return;
    const t = setTimeout(() => show(turn, true, true), 250);
    return () => clearTimeout(t);
  }, [turn, callKey]);

  const onTime = () => {
    const a = audio.current;
    if (!a) return;
    setTime(a.currentTime);
    const i = currentTurnIndex(offsets, a.currentTime);
    setPlaying((prev) => {
      if (i !== prev && i !== null && !a.paused) show(i, false, true);
      return i;
    });
  };
  const seek = (i: number) => {
    const a = audio.current;
    if (!a || noAudio) return;
    a.currentTime = offsets[i] ?? 0;
    void a.play().catch(() => { /* autoplay blocked: the position still moved */ });
  };
  const toggle = () => { const a = audio.current; if (!a) return; if (a.paused) void a.play().catch(() => undefined); else a.pause(); };
  const seekTo = (s: number) => { const a = audio.current; if (!a) return; a.currentTime = s; onTime(); };
  const nextSpeed = () => { const n = SPEEDS[(SPEEDS.indexOf(speed as (typeof SPEEDS)[number]) + 1) % SPEEDS.length]; setSpeed(n); if (audio.current) audio.current.playbackRate = n; };
  // A recording whose length the browser cannot tell (a stream) falls back to where the last turn starts, plus a little.
  const total = length > 0 ? length : (offsets.length ? offsets[offsets.length - 1] + 5 : 0);

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3 lg:overflow-hidden">
      <div className="sticky top-0 z-10 shrink-0 bg-bg pb-0.5 lg:static">
        {noAudio ? (
          <p className="rounded-card border border-border bg-surface px-3 py-2 text-sm text-muted">No recording was saved for this call, so lines cannot be played.</p>
        ) : (
          <>
            <audio
              ref={audio}
              preload="metadata"
              src={audioUrl}
              onError={() => setNoAudio(true)}
              onLoadedMetadata={(e) => { const d = e.currentTarget.duration; setLength(Number.isFinite(d) ? d : 0); e.currentTarget.playbackRate = speed; }}
              onTimeUpdate={onTime}
              onPlay={() => setIsPlaying(true)}
              onPause={() => { setIsPlaying(false); onTime(); }}
              onEnded={() => { setPlaying(null); setIsPlaying(false); }}
            />
            <PlayerBar playing={isPlaying} time={time} duration={total} offsets={offsets} speed={speed} onToggle={toggle} onSeek={seekTo} onSpeed={nextSpeed} />
          </>
        )}
      </div>
      <div ref={box} className="min-h-0 flex-1 pb-8 lg:overflow-y-auto lg:overscroll-contain lg:px-1">
        {turns.length === 0 ? (
          <p className="py-8 text-center text-sm text-subtle">No turns were recorded for this call.</p>
        ) : (
          <>
            {!noAudio && <p className="mb-2 text-xs text-subtle">Click a line to play from it.</p>}
            <Conversation turns={turns} highlightIndex={turn} playingIndex={playing} onSelectTurn={noAudio ? undefined : seek} persona={persona} speakerLabels={speakerLabels} judgements={judged} onCorrect={onCorrect} />
          </>
        )}
      </div>
    </div>
  );
}
