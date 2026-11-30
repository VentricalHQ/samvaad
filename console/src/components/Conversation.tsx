import { ArrowDown, Check, Cpu, Sparkles } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { sttText } from "@/lib/listener";
import { attemptsLine, timingsText, writerLabel, writerTitle } from "@/lib/writer";
import { cn } from "@/lib/cn";
import { sentimentDot } from "@/lib/format";
import { isNearBottom } from "@/lib/scroll";
import { type Judgement } from "@/lib/judgement";
import { lineName } from "@/lib/lineNames";
import type { Turn } from "@/lib/types";

// An interrupted line was cut off mid-sentence. We only know THAT it was interrupted, not how much
// was heard, so the tail struck through is a visual hint (the last ~40% of the words), not a measurement.
function InterruptedText({ text }: { text: string }) {
  const words = text.split(/\s+/);
  const heard = Math.max(1, Math.ceil(words.length * 0.6));
  return (
    <>
      {words.slice(0, heard).join(" ")}
      {heard < words.length && <span className="text-subtle line-through"> {words.slice(heard).join(" ")}</span>}
    </>
  );
}

function Avatar({ letter }: { letter: string }) {
  return (
    <span aria-hidden className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-accent-soft text-xs font-semibold text-accent">
      {letter}
    </span>
  );
}

// Samvaad's judgement under a bot line: "agrees", or what it would have said instead. Grey when it is only guessing; the top three on hover.
function JudgementChip({ j }: { j: Judgement }) {
  const c = j.chooser, top = c.ranked[0];
  const tip = [`${c.chooser_version ? `Samvaad Chooser ${c.chooser_version}: ` : "Samvaad: "}${c.agree ? "agrees with the bot" : "would have said something else"}${c.guess ? " (only guessing: little to go on)" : ""}`,
    `The bot said: ${lineName(c.controller_pick)}`, "Samvaad's top three:", ...c.ranked.map((r, i) => `${i + 1}. ${lineName(r.id)} ${r.score.toFixed(2)}`)].join("\n");
  const tone = c.guess ? "bg-surface-2 text-subtle" : c.agree ? "bg-success-bg text-success-fg" : "bg-warning-bg text-warning-fg";
  return (
    <span className={cn("inline-flex items-center gap-1 rounded-pill px-1.5 py-px font-medium", tone)} title={tip}>
      {c.agree ? <Check className="h-3 w-3" aria-hidden /> : <Cpu className="h-3 w-3" aria-hidden />}
      {c.agree ? "Samvaad agrees" : <>Samvaad would say: {lineName(top?.id)} <span className="tabular opacity-80">{top ? top.score.toFixed(2) : ""}</span></>}
      {c.guess && <span className="font-normal">· guessing</span>}
    </span>
  );
}

// Chat-style transcript. Bot left with a persona avatar, customer right. `partial` is the live,
// still-being-spoken customer text.
export function Conversation({
  turns, partial, latencyOf = (t) => t.latency_ms, follow = false, persona = "", highlightIndex, playingIndex, onSelectTurn, speakerLabels, judgements, onCorrect,
}: {
  turns: Turn[];
  partial?: string;
  latencyOf?: (t: Turn) => number | null;
  follow?: boolean;
  persona?: string;
  highlightIndex?: number | null; // a turn to mark (opened from the objections inbox)
  playingIndex?: number | null; // the turn being spoken right now in the recording
  onSelectTurn?: (index: number) => void; // makes each line clickable (History: jump the audio to it)
  judgements?: Map<number, Judgement>; // Samvaad's judgement of a bot line, by turn index
  onCorrect?: (t: Turn, j: Judgement | null) => void; // History: "Samvaad was wrong" on a bot line with a judgement, or on a customer line with a Samvaad reading
  speakerLabels?: { bot: string; customer: string }; // a small caption over each line (human calls: "Agent (human)")
}) {
  const end = useRef<HTMLDivElement>(null);
  const stick = useRef(true); // following the newest message?
  const [unseen, setUnseen] = useState(false);
  const scroller = () => end.current?.closest<HTMLElement>("[data-scroll]") ?? null;

  // Scrolling up pauses auto-scroll; scrolling back to the bottom resumes it.
  useEffect(() => {
    const box = scroller();
    if (!follow || !box) return;
    const onScroll = () => {
      stick.current = isNearBottom(box);
      if (stick.current) setUnseen(false);
    };
    box.addEventListener("scroll", onScroll, { passive: true });
    return () => box.removeEventListener("scroll", onScroll);
  }, [follow]);

  useEffect(() => {
    if (turns.length === 0) { stick.current = true; setUnseen(false); }
  }, [turns.length]);

  useEffect(() => {
    // Scroll only the transcript container (scrollIntoView would also move the page). Instant, not smooth:
    // a smooth scroll fires intermediate scroll events that would read as "the operator scrolled up".
    const box = scroller();
    if (!follow || !box) return;
    if (stick.current) box.scrollTo({ top: box.scrollHeight });
    else setUnseen(true);
  }, [follow, turns.length, partial]);

  const jumpToNewest = () => {
    const box = scroller();
    stick.current = true;
    setUnseen(false);
    box?.scrollTo({ top: box.scrollHeight });
  };
  const letter = (persona.trim()[0] ?? "A").toUpperCase();

  return (
    <ul className="space-y-3" aria-live={follow ? "polite" : undefined}>
      {turns.filter(Boolean).map((t) => {
        const bot = t.speaker === "bot";
        const ms = bot ? latencyOf(t) : null;
        return (
          <li
            key={t.index}
            data-turn-index={t.index}
            className={cn("flex gap-2 rounded-card", bot ? "justify-start" : "justify-end", highlightIndex === t.index && "bg-warning-bg/50 p-2 ring-2 ring-warning-fg/40")}
          >
            {bot && <Avatar letter={letter} />}
            <div className={cn("flex min-w-0 max-w-[82%] flex-col", bot ? "items-start" : "items-end")}>
              {speakerLabels && <span className="mb-0.5 text-[11px] font-medium text-subtle">{bot ? speakerLabels.bot : speakerLabels.customer}</span>}
              <div
                {...(onSelectTurn ? {
                  role: "button", tabIndex: 0, title: "Play from here",
                  onClick: () => onSelectTurn(t.index),
                  onKeyDown: (e: React.KeyboardEvent) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onSelectTurn(t.index); } },
                } : {})}
                className={cn(
                  "rounded-card px-3.5 py-2 text-sm",
                  bot ? "rounded-tl-sm bg-surface-2 text-text" : "rounded-tr-sm bg-accent-soft text-text",
                  t.interrupted && "opacity-60",
                  onSelectTurn && "cursor-pointer transition-shadow hover:ring-2 hover:ring-accent/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                  playingIndex === t.index && "ring-2 ring-accent shadow-e-sm",
                )}
              >
                {t.interrupted ? <InterruptedText text={t.text} /> : t.text}
              </div>
              <div className="mt-1 flex items-center gap-2 text-[11px] text-subtle">
                {bot && t.generated && (
                  <span title="Written live by AI" className="inline-flex items-center text-accent">
                    <Sparkles className="h-3 w-3" aria-hidden />
                    <span className="sr-only">Written live by AI</span>
                  </span>
                )}
                {bot && t.decided_by && <span className="text-subtle" title={t.decided_by === "samvad" ? "Samvaad's reply chooser picked this line" : "The controller's rules picked this line"}>decided by {t.decided_by === "samvad" ? "Samvaad" : t.decided_by}</span>}
                {!bot && sttText(t.listener, t.stt_ms) && <span className="tabular text-subtle" title="Who turned the speech into text, and how long after the customer stopped">heard by {sttText(t.listener, t.stt_ms)}</span>}
                {bot && t.writer && <span className={cn("rounded-pill px-1.5 py-px font-medium", t.writer.backend_used === "samvad" ? "bg-accent-soft text-accent" : t.writer.backend_used === "sarvam" ? "bg-warning-bg text-warning-fg" : "bg-neutral-bg text-neutral-fg")} title={writerTitle(t.writer)}>{writerLabel(t.writer)}{t.writer.writer_version ? ` ${t.writer.writer_version}` : ""}</span>}
                {bot && t.timings?.first_sentence_reused && <span className="rounded-pill bg-info-bg px-1.5 py-px font-medium text-info-fg" title="The first sentence was spoken before the whole reply was written">first sentence early</span>}
                {bot && timingsText(t.timings) && <span className="tabular text-subtle">{timingsText(t.timings)}</span>}
                {bot && attemptsLine(t.writer) && <span className="text-subtle" title="Each writer tried on this turn">{attemptsLine(t.writer)}</span>}
                {bot && judgements?.get(t.index) && <JudgementChip j={judgements.get(t.index)!} />}
                {onCorrect && bot && judgements?.get(t.index) && (judgements.get(t.index)!.chooser.agree === false || t.decided_by === "samvad") && <button type="button" onClick={() => onCorrect(t, judgements.get(t.index)!)} className="text-accent hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">Samvaad was wrong…</button>}
                {onCorrect && !bot && t.shadow?.label && <button type="button" onClick={() => onCorrect(t, null)} className="text-accent hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">Misread…</button>}
                {bot && t.fallback && <span className="rounded-pill bg-neutral-bg px-1.5 py-px font-medium text-neutral-fg" title="The AI line was not used; the scripted line was spoken">script fallback</span>}
                {t.interrupted && <span className="rounded-pill bg-warning-bg px-1.5 py-px font-medium text-warning-fg">interrupted</span>}
                {ms != null && (
                  <span className="tabular" title={`Reply latency ${ms} ms: from the customer finishing to the bot's first audio`}>
                    {ms} ms
                  </span>
                )}
                {!bot && t.shadow?.label && (
                  <span className="inline-flex items-center gap-1 rounded-pill bg-surface-2 px-1.5 py-px text-muted" title={`Samvaad's reading of this line${t.shadow.model_version ? ` (${t.shadow.model_version})` : ""}: it records a prediction and never changes what the bot says`}>
                    <Cpu className="h-3 w-3" aria-hidden />{t.shadow.label.replace(/_/g, " ")}{typeof t.shadow.confidence === "number" && <span className="tabular text-subtle">{Math.round(t.shadow.confidence * 100)}%</span>}
                  </span>
                )}
                {!bot && t.sentiment && (
                  <span className="inline-flex items-center gap-1" title={`Sentiment: ${t.sentiment}`}>
                    <span className={cn("h-1.5 w-1.5 rounded-full", sentimentDot(t.sentiment))} aria-hidden />
                    <span className="sr-only">{t.sentiment}</span>
                  </span>
                )}
              </div>
            </div>
          </li>
        );
      })}
      {partial ? (
        <li className="flex justify-end gap-2">
          <div className="flex max-w-[82%] flex-col items-end">
            <div className="rounded-card rounded-tr-sm border border-dashed border-border px-3.5 py-2 text-sm italic text-subtle">
              {partial}
            </div>
            <div className="mt-1 flex items-center gap-1 text-[11px] text-subtle" role="status">
              <span className="flex items-end gap-0.5" aria-hidden>
                {[0, 150, 300].map((d) => (
                  <span key={d} className="h-1 w-1 animate-bounce rounded-full bg-accent" style={{ animationDelay: `${d}ms` }} />
                ))}
              </span>
              speaking…
            </div>
          </div>
        </li>
      ) : null}
      <div ref={end} />
      {unseen && (
        // Zero-height sticky anchor: floats the pill above the bottom edge without taking layout space.
        <li className="pointer-events-none sticky bottom-4 z-10 h-0 list-none">
          <button
            type="button"
            onClick={jumpToNewest}
            className="pointer-events-auto absolute bottom-0 left-1/2 inline-flex -translate-x-1/2 items-center gap-1.5 rounded-pill bg-accent px-3 py-1.5 text-xs font-medium text-accent-fg shadow-e-md hover:bg-accent-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            <ArrowDown className="h-3.5 w-3.5" />
            New messages
          </button>
        </li>
      )}
    </ul>
  );
}
