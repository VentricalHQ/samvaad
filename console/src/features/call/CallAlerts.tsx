import { useEffect, useRef, useState } from "react";
import { TriangleAlert, X } from "lucide-react";
import { useAudio } from "@/audio/AudioProvider";
import { cn } from "@/lib/cn";
import { statusOf, type CallState } from "./callState";

type Alert = { key: string; title: string; detail?: string };

// Banners for things that end or break a call: the browser's audio socket dropping mid-call, and
// every `error` event the session publishes. Dismissible, reset on the next call.
export function CallAlerts({ state }: { state: CallState }) {
  const audio = useAudio();
  const status = statusOf(state);
  const [drop, setDrop] = useState<{ callId: string | null; reason: string } | null>(null);
  const [dismissed, setDismissed] = useState<Set<string>>(new Set());
  const prev = useRef(audio.state);
  const live = status === "on_call" || status === "handover";

  // connected -> idle/error = the audio socket went away (dropped, or the operator pressed
  // Disconnect). If a call was live just before, it ends with it. The server publishes call.ended
  // in the same instant, so judge liveness from the previous render, not this one.
  const wasLive = useRef(false);
  useEffect(() => {
    if (prev.current === "connected" && audio.state !== "connected" && wasLive.current) {
      setDrop({ callId: state.callId, reason: audio.error ?? "" });
    }
    prev.current = audio.state;
    wasLive.current = live;
  }, [audio.state, audio.error, live, state.callId]);

  const alerts: Alert[] = [];
  if (drop && drop.callId === state.callId) {
    alerts.push({
      key: `drop:${drop.callId}`,
      title: "Audio disconnected, call ended",
      detail: drop.reason ? `${drop.reason}. Reconnect audio before starting the next call.` : "Reconnect audio before starting the next call.",
    });
  }
  const dropShown = alerts.length > 0;
  state.errors.forEach((message, i) => {
    // The session reports the same drop as its own error; one banner is enough.
    if (dropShown && message === "audio stream ended unexpectedly") return;
    alerts.push({ key: `err:${state.callId}:${i}`, title: message });
  });

  const visible = alerts.filter((a) => !dismissed.has(a.key));
  if (visible.length === 0) return null;
  return (
    <div className="space-y-2" role="alert">
      {visible.map((a) => (
        <div key={a.key} className={cn("flex items-start gap-2.5 rounded-card border border-danger-bg bg-danger-bg/60 p-3 text-sm text-danger-fg")}>
          <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" />
          <div className="min-w-0 flex-1">
            <p className="break-words font-medium">{a.title}</p>
            {a.detail && <p className="mt-0.5 text-xs">{a.detail}</p>}
          </div>
          <button
            type="button"
            aria-label="Dismiss"
            onClick={() => setDismissed((d) => new Set(d).add(a.key))}
            className="rounded-md p-1 hover:bg-danger-bg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      ))}
    </div>
  );
}
