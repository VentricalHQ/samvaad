import { useEffect, useRef, useState } from "react";
import { Pause, Play } from "lucide-react";
import { Skeleton } from "@/design-system";
import { api as callsApi } from "@/lib/api";
import { getHumanCallsApi } from "@/lib/humanCallsApi";
import type { ObjectionsApi, ObjEntry } from "@/lib/objections";
import { turnOffsets } from "../history/model";
import { isHumanCallId, offsetsOf } from "../human/model";

type Line = { speaker: "bot" | "customer"; text: string; hit: boolean };
type Moment = { agent: string; lines: Line[]; audioUrl: string | null; start: number; end: number };
type State = { status: "loading" } | { status: "none" } | { status: "error"; message: string } | { status: "ready"; moment: Moment };

const AROUND = 2; // turns shown before and after the remark
const CLIP_MAX_S = 20;

// The turns around a suggestion's remark. Both kinds of call give the whole transcript; if the bot call cannot be loaded
// the server's own one-line context is used instead (without sound).
async function loadMoment(api: ObjectionsApi, entry: ObjEntry): Promise<Moment | null> {
  const i = entry.turn_index;
  if (entry.call_id && isHumanCallId(entry.call_id) && i != null) {
    const hc = getHumanCallsApi();
    const rec = await hc.get(entry.call_id);
    const turns = rec.turns ?? [];
    if (!turns[i]) return null;
    const offs = offsetsOf(turns);
    const from = Math.max(0, i - AROUND);
    return {
      agent: "Human",
      lines: turns.slice(from, i + AROUND + 1).map((t, k) => ({ speaker: t.speaker === "agent" ? "bot" : "customer", text: t.text, hit: from + k === i })),
      audioUrl: hc.audioUrl(entry.call_id), start: offs[i], end: Math.min(offs[i + 1] ?? offs[i] + CLIP_MAX_S, offs[i] + CLIP_MAX_S),
    };
  }
  if (entry.call_id && i != null) {
    try {
      const call = await callsApi.call(entry.call_id);
      const t = call.turns[i];
      if (t) {
        const offs = turnOffsets(call.turns, call.started_at);
        const from = Math.max(0, i - AROUND);
        return {
          agent: "Bot",
          lines: call.turns.slice(from, i + AROUND + 1).map((x, k) => ({ speaker: x.speaker as "bot" | "customer", text: x.text, hit: from + k === i })),
          audioUrl: callsApi.recordingUrl(entry.call_id), start: offs[i], end: Math.min(offs[i + 1] ?? offs[i] + CLIP_MAX_S, offs[i] + CLIP_MAX_S),
        };
      }
    } catch { /* fall back to the server's own context */ }
  }
  const ctx = await api.context(entry.id);
  if (!ctx) return null;
  return {
    agent: "Bot",
    lines: [ctx.before && { ...ctx.before, hit: false }, { ...ctx.line, hit: true }, ctx.after && { ...ctx.after, hit: false }].filter(Boolean) as Line[],
    audioUrl: null, start: 0, end: 0,
  };
}

// Plays the remark and the reply that followed it, then stops.
function PlayMoment({ url, start, end }: { url: string; start: number; end: number }) {
  const el = useRef<HTMLAudioElement | null>(null);
  const [playing, setPlaying] = useState(false);
  const [failed, setFailed] = useState(false);
  useEffect(() => () => { el.current?.pause(); }, []);
  if (failed) return <span className="text-xs text-subtle">No recording for this call</span>;
  const toggle = () => {
    if (playing) { el.current?.pause(); setPlaying(false); return; }
    const a = el.current ?? (el.current = new Audio(url));
    a.onerror = () => { setFailed(true); setPlaying(false); };
    a.ontimeupdate = () => { if (a.currentTime >= end) { a.pause(); setPlaying(false); } };
    a.onended = () => setPlaying(false);
    const go = () => { a.currentTime = start; a.play().then(() => setPlaying(true), () => setFailed(true)); };
    if (a.readyState >= 1) go(); else a.onloadedmetadata = go;
  };
  return (
    <button type="button" onClick={toggle} aria-label={playing ? "Pause this moment" : "Play this moment"} className="inline-flex h-7 items-center gap-1.5 rounded-input px-2 text-xs font-medium text-accent hover:bg-accent-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
      {playing ? <Pause className="h-3.5 w-3.5" aria-hidden /> : <Play className="h-3.5 w-3.5" aria-hidden />}{playing ? "Pause" : "Play this moment"}
    </button>
  );
}

export function ContextSnippet({ api, entry }: { api: ObjectionsApi; entry: ObjEntry }) {
  const [state, setState] = useState<State>({ status: "loading" });
  useEffect(() => {
    let live = true;
    loadMoment(api, entry).then(
      (m) => live && setState(m ? { status: "ready", moment: m } : { status: "none" }),
      (e: Error) => live && setState({ status: "error", message: e.message }),
    );
    return () => { live = false; };
  }, [api, entry.id]); // eslint-disable-line react-hooks/exhaustive-deps

  if (state.status === "none") return null;
  if (state.status === "loading") return <div className="space-y-1.5" aria-busy="true"><Skeleton className="h-3.5 w-2/3" /><Skeleton className="h-3.5 w-1/2" /></div>;
  if (state.status === "error") return <p className="text-xs text-subtle">Could not load the call context: {state.message}</p>;
  const { agent, lines, audioUrl, start, end } = state.moment;
  return (
    <figure className="space-y-1 rounded-input border border-border bg-surface-2/40 p-3 text-sm" aria-label="Where this was said">
      {lines.map((l, k) => l.hit ? (
        <p key={k} className="rounded-sm bg-accent-soft px-1.5 py-0.5 text-text"><span className="mr-1.5 text-xs font-medium uppercase tracking-wide text-accent">{l.speaker === "bot" ? agent : "Customer"}</span>{l.text}</p>
      ) : (
        <p key={k} className="px-1.5 text-muted"><span className="mr-1.5 text-xs font-medium uppercase tracking-wide text-subtle">{l.speaker === "bot" ? agent : "Customer"}</span>{l.text}</p>
      ))}
      {audioUrl && <div className="pt-1"><PlayMoment url={audioUrl} start={start} end={end} /></div>}
    </figure>
  );
}
