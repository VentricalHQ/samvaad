import { useEffect, useState } from "react";
import { useCall } from "@/features/call/CallProvider";
import { getCallChoice } from "@/lib/callChoice";
import { fetchCallOptions, fetchRunVersions } from "@/lib/versions";

export type Live = { script: string | null; scriptStatus: string | null; scriptFamily?: string | null; samvad: string | null; samvadStatus: string | null };

// What new calls would use right now: the live script and the current Samvaad bundle, with their status. Not refreshed during a call,
// so it keeps showing what that call started with.
export function useLive(): Live {
  const { status } = useCall();
  const onCall = status === "on_call" || status === "handover";
  const [live, setLive] = useState<Live>({ script: null, scriptStatus: null, samvad: null, samvadStatus: null });
  useEffect(() => {
    if (onCall) return;
    let ok = true;
    void Promise.all([fetchRunVersions(), fetchCallOptions()]).then(([v, o]) => {
      if (!ok) return;
      const script = o?.default_script ?? v.script, samvad = o?.default_model ?? v.model;
      setLive({ script, scriptStatus: o?.scripts.find((s) => s.version === script)?.status ?? null, scriptFamily: o?.scripts.find((s) => s.version === script)?.family ?? null, samvad, samvadStatus: o?.models.find((m) => m.version === samvad)?.status ?? null });
    });
    return () => { ok = false; };
  }, [onCall]);
  // During a call, what that call was started with (it may not be the default).
  const choice = onCall ? getCallChoice() : null;
  return choice ? { script: choice.script ?? live.script, scriptStatus: choice.scriptStatus, scriptFamily: choice.scriptFamily, samvad: choice.samvad ?? live.samvad, samvadStatus: choice.samvadStatus } : live;
}
