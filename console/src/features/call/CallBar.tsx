import { useCallback, useEffect, useRef, useState, useSyncExternalStore, type FormEvent } from "react";
import { Phone, PhoneOff, RotateCcw, UserRound } from "lucide-react";
import { useAudio } from "@/audio/AudioProvider";
import { Switch } from "@/components/Switch";
import { ModePill } from "@/components/ModePill";
import { OutcomePill } from "@/components/OutcomePill";
import { StatusPill } from "@/design-system";
import { api, ApiError } from "@/lib/api";
import { cn } from "@/lib/cn";
import { formatCallback, formatClock, sentimentTone, stageLabel } from "@/lib/format";
import { useNow } from "@/lib/useNow";
import { familyName } from "@/lib/family";
import { listenerName } from "@/lib/listener";
import { setCallChoice } from "@/lib/callChoice";
import { callStart, getSnap, subscribe } from "@/lib/callStart";
import { mockVariantWanted } from "@/lib/objectionsApi";
import { fetchPersonas, NO_SCRIPT, type PersonaList } from "@/lib/personas";
import type { ConvMode } from "@/lib/types";
import { SPEED_LABEL, bundleLabel, scriptFamilyName, scriptLabel, scriptsFor, fetchCallOptions, type CallOptions } from "@/lib/versions";
import { AudioSetup } from "./AudioSetup";
import { HearVoice } from "./HearVoice";
import { useCall } from "./CallProvider";
import { callSeconds, currentStage } from "./callState";

const roundBtn =
  "inline-flex h-12 select-none items-center justify-center gap-2 whitespace-nowrap rounded-full px-6 text-md font-semibold transition-opacity focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-surface disabled:cursor-not-allowed disabled:opacity-40";

// The sticky call bar under the app top bar: Ready (name + Call), On call (live info + Take over / End),
// Ended (outcome + Next call). The audio chip on the right opens device setup.
export function CallBar({ name, setName }: { name: string; setName: (n: string) => void }) {
  const { state, status, health, syncEnded, dispatch, stageOrder, optionalStages } = useCall();
  const [callMode, setCallMode] = useState<ConvMode>("script"); // "agent": an instruction-led call, no script (the agent's words appear as text; Suno listens)
  const [instruction, setInstruction] = useState("");
  const mode: ConvMode = callMode;
  const audio = useAudio();
  const [setupOpen, setSetupOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const autoOpened = useRef(false);
  const starting = useSyncExternalStore(subscribe, getSnap).active; // a start is in progress: no second Start until it settles
  const live = status === "on_call" || status === "handover";
  const now = useNow(live);
  const persona = health?.agent_name ?? "";
  const hasHub = health != null && health.audio_connected !== null; // null = replay: no audio needed
  const audioOk = !hasHub || audio.state === "connected";

  // The script and model the next call (or this one) uses. Fetched when not on a call, so a call shows what it started with
  // even if someone makes another version live while it runs.
  const [options, setOptions] = useState<CallOptions | null>(null); // the Samvaad bundles a call can start with
  const [bundle, setBundle] = useState<string | null>(null); // the one chosen (null until options arrive)
  const [scriptSel, setScriptSel] = useState<string | null>(null); // the script chosen for the call
  const [ledChoice, setLedChoice] = useState<boolean | null>(null); // Samvaad-led switch (null: the server's default)
  const ledAvailable = options?.samvad_led !== false && options?.samvad_led !== undefined; // no chooser, no switch
  const led = ledChoice ?? options?.default_samvad_led ?? true;
  // Which model writes the replies on this call (only when the server has the writer): Samvaad's own, with Sarvam as the backup, or Sarvam alone.
  const [writerSel, setWriterSel] = useState<string | null>(null);
  const samvadDown = options?.samvad_server_up === false; // the Samvaad server is not running: it can't be chosen
  // Who listens (speech to text): Sarvam, or Samvaad Suno when the server has it. If Suno is down the call still starts, on Sarvam.
  const [listenerSel, setListenerSel] = useState<string | null>(null);
  const sunoDown = options?.suno_server_up === false;
  const listenerShown = !!options && (options.listeners?.length ?? 0) > 1;
  const listener = listenerShown ? (listenerSel ?? options?.default_listener ?? "sarvam") : null;
  // Experimental speed-ups: independent switches, all off unless the server's default says otherwise.
  const [speedSel, setSpeedSel] = useState<string[] | null>(null);
  const speedOptions = options?.speed_switches ?? [];
  const speed = speedSel ?? options?.default_speed ?? [];
  const writerShown = !!options && options.samvad_writes !== false && (options.writer_backends?.length ?? 0) > 1;
  const writer = writerShown ? (writerSel ?? (samvadDown ? "sarvam" : options?.default_writer_backend ?? "sarvam")) : null;
  // A test version of Samvaad Likho (e.g. 0.4.2); empty is the default server. Only when Samvaad is the writer and the server lists versions.
  const [writerVerSel, setWriterVerSel] = useState("");
  const writerVersions = options?.writer_versions ?? [];
  const writerVerShown = writerVersions.length > 0 && (writer ?? options?.default_writer_backend) === "samvad";
  const [personas, setPersonas] = useState<PersonaList | null>(null); // who can speak (null: the server has no picker)
  const [personaSel, setPersonaSel] = useState<string | null>(null);
  const personaId = personaSel ?? personas?.default ?? null;
  const chosen = personas?.personas.find((x) => x.id === personaId) ?? null;
  // The scripts this persona can speak, and the one a call uses unless another is picked: its own live script.
  const scriptChoices = options ? scriptsFor(options, personaId) : [];
  const defaultScript = chosen?.live_script ?? options?.default_script ?? null;
  const pickPersona = (id: string) => { setPersonaSel(id); setScriptSel(null); }; // back to the new persona's live script, never another persona's
  useEffect(() => {
    if (live) return;
    let ok = true;
    void fetchCallOptions().then((o) => { if (ok) { setOptions(o); setInstruction((cur) => cur || o?.agent?.default_instruction || ""); setBundle((cur) => cur ?? o?.default_model ?? null); setScriptSel((cur) => cur ?? o?.default_script ?? null); } });
    return () => { ok = false; };
  }, [live]);

  useEffect(() => {
    if (live) return;
    let ok = true;
    void fetchPersonas().then((r) => { if (ok) setPersonas(r); });
    return () => { ok = false; };
  }, [live]);

  // First visit with no audio yet: open device setup once, so the operator is never left guessing.
  useEffect(() => {
    // Not while a silent reconnect is being decided, and not when the chip already says what is wrong.
    if (hasHub && audio.state === "idle" && !audio.autoPending && !audio.notice && !autoOpened.current) {
      autoOpened.current = true;
      setSetupOpen(true);
    }
  }, [hasHub, audio.state, audio.autoPending, audio.notice]);

  const run = async (fn: () => Promise<unknown>, liveAction = false) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
    } catch (e) {
      // 409 on End / Take over = the call already ended on its own: show Ended, not an error.
      if (liveAction && e instanceof ApiError && e.status === 409) await syncEnded();
      else setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  // Warm the voice up as soon as the name is known (after a short pause in typing, on leaving the field, and again at Start if
  // the name changed), so the first words of the call come out sooner. Never blocks or shows anything.
  const warmed = useRef("");
  const prewarm = useCallback(() => {
    const n = name.trim();
    const key = `${n}|${personaId}|${scriptSel}`; // a different voice or script needs warming again
    if (!n || key === warmed.current || mockVariantWanted()) return;
    warmed.current = key;
    api.prewarm(n, options && scriptSel && scriptSel !== defaultScript ? scriptSel : undefined, personaId ?? undefined);
  }, [name, options, scriptSel, defaultScript, personaId]);
  useEffect(() => {
    if (status !== "idle" || !name.trim()) return;
    const t = setTimeout(prewarm, 700);
    return () => clearTimeout(t);
  }, [name, status, prewarm]);

  // Sends the start request and tracks it for the starting screen. Retry stops any half-started call, then sends it again.
  const go = () => {
    callStart.begin(name.trim(), () => { void api.stopCall().catch(() => undefined).then(go); });
    void run(async () => {
      try {
        await api.startCall(name.trim(), mode, options && bundle && bundle !== options.default_model ? bundle : undefined, options && scriptSel && scriptSel !== defaultScript ? scriptSel : undefined, ledAvailable && !led ? false : undefined, personaId ?? undefined, writer ?? undefined, listener ?? undefined, speed, writerVerShown && writerVerSel ? writerVerSel : undefined, mode === "agent" ? instruction : undefined);
        if (callStart.wasCancelled()) await api.stopCall().catch(() => undefined); // the operator gave up while it was starting
        else callStart.mark("posted");
      } catch (e) { callStart.fail(e instanceof Error ? e.message : String(e)); throw e; }
    });
  };

  const start = (e: FormEvent) => {
    e.preventDefault();
    prewarm();
    if (options) { const sc = scriptSel ?? defaultScript, sm = bundle ?? options.default_model; setCallChoice({ script: sc, scriptStatus: options.scripts.find((x) => x.version === sc)?.status ?? null, scriptFamily: options.scripts.find((x) => x.version === sc)?.family ?? null, samvad: sm, samvadStatus: options.models.find((x) => x.version === sm)?.status ?? null }); }
    if (name.trim() && audioOk && chosen?.has_live_script !== false) go();
  };
  const nextCall = () => {
    dispatch({ type: "reset" });
    setName("");
    setError(null);
  };

  const o = state.outcome;
  const handedOver = state.handover || o?.outcome === "handover";
  const stage = currentStage(state.stages, stageOrder, optionalStages);
  const callback = formatCallback(o?.callback_label, o?.callback_at);

  const chip = hasHub ? (
    <button
      type="button"
      onClick={() => setSetupOpen(true)}
      title={audioOk ? "Audio devices" : "Connect audio before calling"}
      className={cn(
        "inline-flex h-9 shrink-0 items-center gap-2 rounded-pill border px-3.5 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
        audio.state === "connected"
          ? "border-border bg-surface text-text hover:bg-surface-2"
          : "border-warning-fg/40 bg-warning-bg text-warning-fg hover:opacity-90",
      )}
    >
      <span className={cn("h-2 w-2 rounded-full", audio.state === "connected" ? "bg-success-fg" : "bg-warning-fg")} aria-hidden />
      {audio.state === "connected"
        ? "Audio: connected"
        : audio.state === "connecting"
          ? "Connecting…"
          : audio.retrying
            ? "Reconnecting…"
            : audio.notice
              ? audio.notice
              : audio.perm === "denied"
                ? "Mic blocked"
                : "Connect audio"}
    </button>
  ) : null;

  return (
    <div className="sticky top-0 z-20 shrink-0 border-b border-border bg-surface/95 shadow-e-sm backdrop-blur">
      <div className="mx-auto flex min-h-[4.5rem] max-w-screen-2xl flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 md:px-6">
        {status === "idle" && (
          <form onSubmit={start} className="flex min-w-0 flex-1 flex-col gap-3">
            <div className="flex flex-wrap items-center gap-3">
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                onBlur={prewarm}
                placeholder="Lead name"
                aria-label="Lead name"
                autoComplete="off"
                className="h-12 w-full min-w-0 rounded-input border border-border bg-surface px-4 text-md text-text placeholder:text-subtle focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60 sm:w-80"
              />
              <button
                type="submit"
                disabled={!name.trim() || !audioOk || busy || starting || (mode === "agent" ? !options?.agent?.available || options?.agent?.suno_up === false || !instruction.trim() : chosen?.has_live_script === false)}
                title={chosen?.has_live_script === false ? `${chosen.name}: ${NO_SCRIPT}` : audioOk ? "Start the call" : "Connect audio first"}
                className={cn(roundBtn, "h-12 rounded-input bg-sun px-7 text-sun-fg hover:brightness-95")}
              >
                <Phone className="h-5 w-5" />
                Start call
              </button>
              {!audioOk && <span className="text-sm text-warning-fg">Connect audio first</span>}
              {error && <span role="alert" className="text-sm text-danger-fg">{error}</span>}
            </div>
            <div className="flex flex-wrap items-center gap-x-5 gap-y-2 text-sm">
              {options?.agent && (
                <label className="inline-flex items-center gap-2 text-muted">
                  <span>Mode</span>
                  <select value={callMode} onChange={(e) => setCallMode(e.target.value as ConvMode)} aria-label="How the agent runs this call" className="h-8 rounded-input border border-border bg-surface px-2 text-sm text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
                    <option value="script">Script (today)</option>
                    <option value="agent" disabled={!options.agent.available}>Instruction-led (no script, text only){options.agent.available ? "" : " — needs Sarvam's language model"}</option>
                  </select>
                </label>
              )}
              {mode === "agent" && options?.agent && (
                <div className="basis-full space-y-1">
                  <label className="block text-muted"><span>Instruction: who the agent is and how the call goes</span>
                    <textarea value={instruction} onChange={(e) => setInstruction(e.target.value)} rows={6} maxLength={6000} aria-label="Instruction for the agent" className="mt-1 w-full rounded-input border border-border bg-surface px-3 py-2 text-sm leading-relaxed text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring" />
                  </label>
                  <p className="text-xs text-muted">The agent listens with Suno only. There is no voice yet: what it says appears in the transcript as text. The language model is Sarvam's, so each turn costs about Rs 0.03. {options.agent.suno_up === false && <span className="text-warning-fg">Suno is not running.</span>}</p>
                </div>
              )}
              {personas && (
                <label className="inline-flex items-center gap-2 text-muted">
                  <span>Persona</span>
                  <select value={personaId ?? ""} onChange={(e) => pickPersona(e.target.value)} aria-label="Who speaks on this call" className="h-8 rounded-input border border-border bg-surface px-2 text-sm text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60">
                    {personas.personas.map((x) => <option key={x.id} value={x.id} disabled={!x.has_live_script}>{x.has_live_script ? x.name : `${x.name} — ${NO_SCRIPT}`}</option>)}
                  </select>
                  {chosen && chosen.has_live_script && <HearVoice persona={chosen.id} name={chosen.name} />}
                </label>
              )}
              {options && scriptChoices.length > 0 && (
                <label className="inline-flex items-center gap-2 text-muted">
                  <span>Script</span>
                  <select value={scriptSel ?? defaultScript ?? ""} onChange={(e) => setScriptSel(e.target.value)} aria-label="Script version for this call" className="h-8 rounded-input border border-border bg-surface px-2 text-sm text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60">
                    {scriptChoices.map((s) => <option key={s.version} value={s.version}>{scriptLabel(s)}</option>)}
                    {(["own", "sop"] as const).filter((f) => chosen?.scripts && !chosen.scripts.some((x) => x.family === f)).map((f) => <option key={f} value="" disabled>{scriptFamilyName(f)} — none yet</option>)}
                  </select>
                </label>
              )}
              {options && options.models.length > 0 && (
                <label className="inline-flex items-center gap-2 text-muted">
                  <span>Model</span>
                  <select value={bundle ?? options.default_model ?? ""} onChange={(e) => setBundle(e.target.value)} aria-label="Samvaad version for this call" className="h-8 rounded-input border border-border bg-surface px-2 text-sm text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60">
                    {options.models.map((m) => <option key={m.version} value={m.version}>{bundleLabel(m)}</option>)}
                  </select>
                </label>
              )}
              {listenerShown && options && (
                <label className="inline-flex items-center gap-2 text-muted">
                  <span>Listener</span>
                  <select value={listener ?? ""} onChange={(e) => setListenerSel(e.target.value)} aria-label="Who turns the customer's speech into text" className="h-8 rounded-input border border-border bg-surface px-2 text-sm text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60">
                    {(options.listeners ?? []).map((l) => <option key={l} value={l}>{listenerName(l)}{l === "suno" && sunoDown ? " (not running, Sarvam will listen)" : ""}</option>)}
                  </select>
                </label>
              )}
              {writerShown && options && (
                <label className="inline-flex items-center gap-2 text-muted">
                  <span>Reply writer</span>
                  <select value={writer ?? ""} onChange={(e) => setWriterSel(e.target.value)} aria-label="Which model writes the replies on this call" className="h-8 rounded-input border border-border bg-surface px-2 text-sm text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60">
                    {(options.writer_backends ?? []).map((b) => <option key={b} value={b} disabled={b === "samvad" && samvadDown}>{b === "samvad" ? familyName("reply-writer") : "Sarvam"}</option>)}
                  </select>
                  {samvadDown && <span className="text-xs text-warning-fg">Samvaad server not running: calls use Sarvam</span>}
                </label>
              )}
              {writerVerShown && (
                <label className="inline-flex items-center gap-2 text-muted">
                  <span>Writer version</span>
                  <select value={writerVerSel} onChange={(e) => setWriterVerSel(e.target.value)} aria-label="Which version of the Samvaad writer to use on this call" className="h-8 rounded-input border border-border bg-surface px-2 text-sm text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60">
                    <option value="">Default server</option>
                    {writerVersions.map((v) => <option key={v} value={v}>{v}</option>)}
                  </select>
                </label>
              )}
              {speedOptions.length > 0 && (
                <fieldset className="inline-flex flex-wrap items-center gap-x-3 gap-y-1 text-muted" title="Experimental. Only has an effect when Samvaad Likho writes the replies.">
                  <legend className="sr-only">Experimental speed</legend>
                  <span>Experimental speed</span>
                  {speedOptions.map((s) => <label key={s} className="inline-flex items-center gap-1.5"><input type="checkbox" checked={speed.includes(s)} onChange={(e) => setSpeedSel(e.target.checked ? [...speed, s] : speed.filter((x) => x !== s))} />{SPEED_LABEL[s] ?? s}</label>)}
                </fieldset>
              )}
              {ledAvailable && <Switch on={led} onChange={setLedChoice} label="Samvaad-led" hint={led ? "on" : "off"} />}
            </div>
          </form>
        )}

        {live && (
          <>
            <div className="flex min-w-0 basis-full flex-wrap items-center gap-x-4 gap-y-1 sm:flex-1 sm:basis-0">
              <span className="relative flex h-3 w-3 shrink-0" aria-hidden>
                <span className={cn("absolute inline-flex h-full w-full animate-ping rounded-full opacity-60", handedOver ? "bg-warning-fg" : "bg-danger-fg")} />
                <span className={cn("relative inline-flex h-3 w-3 rounded-full", handedOver ? "bg-warning-fg" : "bg-danger-fg")} />
              </span>
              <div className="min-w-0">
                <p className="flex items-center gap-2 truncate text-lg font-semibold leading-tight">
                  <span className="truncate">{state.leadName}</span>
                  <ModePill mode={state.mode} />
                </p>
                <p className="text-xs text-subtle">{persona ? `${persona} (AI)` : "AI"}</p>
              </div>
              <span className="tabular text-lg font-semibold" aria-label="Call duration">{formatClock(callSeconds(state, now))}</span>
              <StatusPill tone={handedOver ? "warning" : "info"} className="normal-case">
                {handedOver ? "Bot handed over" : stageLabel(stage)}
              </StatusPill>
              {state.sentiment && <StatusPill tone={sentimentTone(state.sentiment)} className="normal-case">{state.sentiment}</StatusPill>}
            </div>
            <div className="flex items-center gap-3">
              {status === "on_call" && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void run(api.takeOver, true)}
                  className={cn(roundBtn, "h-11 border border-warning-fg/40 bg-warning-bg px-5 text-base text-warning-fg hover:opacity-90")}
                >
                  <UserRound className="h-4 w-4" />
                  Take over
                </button>
              )}
              <button
                type="button"
                disabled={busy}
                onClick={() => void run(api.stopCall, true)}
                className={cn(roundBtn, "bg-danger-fg text-bg hover:opacity-90")}
              >
                <PhoneOff className="h-5 w-5" />
                End
              </button>
            </div>
          </>
        )}

        {status === "ended" && (
          <>
            <div role="status" className="flex min-w-0 flex-1 flex-wrap items-center gap-x-4 gap-y-1">
              <OutcomePill outcome={o?.outcome ?? null} large />
              <div className="min-w-0">
                <p className="truncate text-md font-semibold leading-tight">
                  {o?.sub_outcome ?? (o ? "Call ended" : "Call ended")}
                  <span className="ml-2 text-sm font-normal text-muted">{state.leadName}</span>
                  {state.mode && <span className="ml-2 align-middle"><ModePill mode={state.mode} /></span>}
                </p>
                {callback && <p className="text-sm text-muted">Callback: {callback}</p>}
                {handedOver && <p className="text-sm text-muted">Bot handed over — take over on the Ozonetel toolbar</p>}
              </div>
              {o?.lead_score != null && (
                <span className="whitespace-nowrap"><span className="tabular text-xl font-semibold">{o.lead_score}</span><span className="ml-1 text-xs text-subtle">/ 100</span></span>
              )}
              <span className="tabular whitespace-nowrap text-sm text-muted">{formatClock(callSeconds(state, now))} call</span>
            </div>
            <button type="button" onClick={nextCall} className={cn(roundBtn, "h-11 bg-accent px-5 text-base text-accent-fg hover:bg-accent-hover")}>
              <RotateCcw className="h-4 w-4" />
              Next call
            </button>
          </>
        )}

        <div className="flex w-full flex-wrap items-center gap-x-3 gap-y-1.5 sm:w-auto">
          {chip}
        </div>
      </div>
      <AudioSetup open={setupOpen} onClose={() => setSetupOpen(false)} />
    </div>
  );
}
