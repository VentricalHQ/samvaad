import { useCallback, useEffect, useMemo, useState } from "react";
import { ArrowLeft } from "lucide-react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Button, Card, ErrorState, Skeleton, StatusPill, Textarea } from "@/design-system";
import { LifecycleBadge } from "@/components/LifecycleBadge";
import { PageContainer } from "@/components/PageContainer";
import { PageHeader } from "@/components/PageHeader";
import { isStable } from "@/features/models/model";
import { cn } from "@/lib/cn";
import { BotError, blankContent, botsApi, changesOf, copy, optLabel, optValue, rangeOf, rupees, sampleEstimate, sameContent, slug, type BotOptions, type BotVersion, type Content, type FieldError, type Opt, type Sample } from "@/lib/bots";
import { settingsApi, type AuditRow } from "@/lib/settings";

const field = "h-8 w-full rounded-input border border-border bg-surface px-2 text-sm text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60 disabled:opacity-50";
const lines = (s: string) => s.split("\n").map((l) => l.trim()).filter(Boolean);

function Field({ t, err, children }: { t: string; err?: string; children: React.ReactNode }) {
  return <label className="block text-sm"><span className="mb-1 block font-medium">{t}</span>{children}{err && <span role="alert" className="mt-0.5 block text-xs text-danger-fg">{err}</span>}</label>;
}
const Select = ({ value, onChange, options, blank }: { value: string; onChange: (v: string) => void; options: Opt[]; blank?: string }) => (
  <select className={field} value={value} onChange={(e) => onChange(e.target.value)}>
    {(blank || !value) && <option value="">{blank ?? "Choose…"}</option>}
    {options.map((o) => <option key={optValue(o)} value={optValue(o)}>{optLabel(o)}</option>)}
  </select>
);

// One bot: Identity, Voice and Tone for the version you are looking at. Save always makes a new candidate; going live is a separate step.
export function BotDetail() {
  const { id = "" } = useParams();
  const isNew = id === "new";
  const nav = useNavigate();
  const [versions, setVersions] = useState<BotVersion[] | null>(null);
  const [options, setOptions] = useState<BotOptions>({});
  const [audit, setAudit] = useState<AuditRow[]>([]);
  const [error, setError] = useState<Error | null>(null);
  const [sel, setSel] = useState<string | null>(null);
  const [draft, setDraft] = useState<Content>(blankContent);
  const [newId, setNewId] = useState("");
  const [by, setBy] = useState("Ashwin");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string; reload?: boolean } | null>(null);
  const [errs, setErrs] = useState<FieldError[]>([]);
  const [played, setPlayed] = useState<Sample | null>(null);
  const [sampling, setSampling] = useState(false);

  useEffect(() => { botsApi.options().then(setOptions, () => undefined); }, []);
  const load = useCallback((pick?: string) => {
    if (isNew) return;
    setError(null);
    botsApi.versions(id).then((vs) => {
      setVersions(vs);
      const v = vs.find((x) => x.version === pick) ?? vs.find((x) => x.is_live) ?? vs[0];
      setSel(v?.version ?? null);
      if (v) setDraft(copy(v.content));
    }, (e: Error) => setError(e));
    settingsApi.audit().then((a) => setAudit(a.filter((r) => r.key === `bot:${id}`)), () => undefined);
  }, [id, isNew]);
  useEffect(() => { setDraft(blankContent()); setMsg(null); setErrs([]); load(); }, [load]);

  const version = versions?.find((v) => v.version === sel);
  const base = useMemo(() => (version ? version.content : blankContent()), [version]);
  const dirty = !sameContent(draft, base);
  const edit = (f: (d: Content) => void) => { const d = copy(draft); f(d); setDraft(d); setMsg(null); setPlayed(null); };
  const errOf = (f: string) => errs.find((e) => e.field === f || e.field.endsWith(`.${f}`))?.reason;
  const cloned = !!draft.voice.voice_id;
  const [pMin, pMax] = rangeOf(options.ranges?.pace, [0.7, 1.3]);
  const [tMin, tMax] = rangeOf(options.ranges?.pitch, [-0.3, 0.3]);
  const [eMin, eMax] = rangeOf(options.ranges?.temperature, [0.3, 0.9]);

  const fail = (e: unknown) => {
    if (e instanceof BotError) {
      setErrs(e.errors);
      setMsg({ ok: false, text: e.status === 409 && !isNew ? "A newer version exists. Reload it and try again." : e.status === 409 ? "That id is already taken." : e.message, reload: e.status === 409 && !isNew });
    } else setMsg({ ok: false, text: (e as Error).message });
  };
  const run = async (fn: () => Promise<unknown>, done: string, pick?: string) => {
    setBusy(true); setMsg(null); setErrs([]);
    try { await fn(); setMsg({ ok: true, text: done }); load(pick); } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const save = async () => {
    setBusy(true); setMsg(null); setErrs([]);
    try {
      if (isNew) { const v = await botsApi.create(newId || slug(draft.name), draft, note.trim(), by.trim() || "console"); void v; nav(`/bots/${encodeURIComponent(newId || slug(draft.name))}`, { replace: true }); return; }
      if (!version) return;
      const v = await botsApi.save(id, changesOf(base, draft), version.version, note.trim(), by.trim() || "console");
      setNote(""); setMsg({ ok: true, text: `Saved as ${v.version}, a candidate. The live version is unchanged.` }); load(v.version);
    } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const play = async () => {
    if (!version) return;
    setSampling(true); setMsg(null);
    try {
      const s = await botsApi.sample(id, version.version, draft.voice.sample_text);
      setPlayed(s);
      await new Audio(`data:audio/wav;base64,${s.audio_b64}`).play();
    } catch (e) { fail(e); } finally { setSampling(false); }
  };

  if (error) return <PageContainer className="w-full"><ErrorState error={error} onRetry={() => load()} /></PageContainer>;
  if (!isNew && !versions) return <PageContainer className="w-full"><Skeleton className="h-64 w-full" /></PageContainer>;
  const liveIdx = versions?.findIndex((v) => v.is_live) ?? -1;
  const missing = isNew && (!draft.name.trim() || !draft.gender || !draft.language || !(newId || slug(draft.name)));
  const t = draft.tone;
  const sampleChars = draft.voice.sample_text.length;
  const est = sampleEstimate(sampleChars, options.tts_inr_per_1000_chars);

  return (
    <PageContainer className="w-full space-y-6">
      <Link to="/bots" className="inline-flex items-center gap-1.5 text-sm font-medium text-accent hover:underline"><ArrowLeft className="h-4 w-4" aria-hidden />All bots</Link>
      <PageHeader title={isNew ? "New bot" : draft.name || id} description={isNew ? "A new bot starts as a candidate (1.0.0). It cannot take calls until it is marked stable and made live." : version ? `Looking at ${version.version}${version.is_live ? " (live)" : ""}. Saving creates a new candidate version.` : undefined} />
      {msg && (
        <p role={msg.ok ? "status" : "alert"} className={cn("flex flex-wrap items-center gap-3 rounded-input border px-3 py-2 text-sm", msg.ok ? "border-success-fg/30 bg-success-bg text-success-fg" : "border-danger-fg/30 bg-danger-bg text-danger-fg")}>
          {msg.text}{msg.reload && <Button size="sm" variant="secondary" onClick={() => { setMsg(null); load(); }}>Reload</Button>}
        </p>
      )}
      {errs.filter((e) => !/^(name|company|gender|language|voice|tone)/.test(e.field)).map((e) => <p key={e.field} role="alert" className="text-sm text-danger-fg">{e.field}: {e.reason}</p>)}

      <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,1fr)_320px]">
        <div className="space-y-4">
          <Card className="space-y-3">
            <h3 className="text-sm font-semibold">Identity</h3>
            <div className="grid gap-3 sm:grid-cols-2">
              <Field t="Name" err={errOf("name")}><input className={field} value={draft.name} onChange={(e) => edit((d) => { d.name = e.target.value; })} /></Field>
              {isNew && <Field t="Id (cannot change later)"><input className={field} value={newId || slug(draft.name)} onChange={(e) => setNewId(slug(e.target.value))} /></Field>}
              <Field t="Company" err={errOf("company")}><input className={field} value={draft.company ?? ""} onChange={(e) => edit((d) => { d.company = e.target.value; })} /></Field>
              <Field t="Gender" err={errOf("gender")}><Select value={draft.gender} options={options.genders ?? []} onChange={(v) => edit((d) => { d.gender = v; })} /></Field>
              <Field t="Language" err={errOf("language")}><Select value={draft.language} options={options.languages ?? []} onChange={(v) => edit((d) => { d.language = v; })} /></Field>
            </div>
          </Card>

          <Card className="space-y-3">
            <h3 className="text-sm font-semibold">Voice</h3>
            <div className="grid gap-3 sm:grid-cols-2">
              <Field t="Speaker" err={errOf("tts_speaker")}><Select value={draft.voice.tts_speaker} options={options.tts_speakers ?? []} onChange={(v) => edit((d) => { d.voice.tts_speaker = v; })} /></Field>
              <Field t="Cloned voice id (leave empty to use the speaker)" err={errOf("voice_id")}><input className={field} value={draft.voice.voice_id ?? ""} onChange={(e) => edit((d) => { d.voice.voice_id = e.target.value.trim() || null; })} /></Field>
            </div>
            {cloned && <p className="rounded-input bg-info-bg px-3 py-2 text-sm text-info-fg">A cloned voice sets its own pace, pitch and temperature, so those are ignored and turned off here.</p>}
            <div className="grid gap-3 sm:grid-cols-3">
              <Field t={`Pace ×${draft.voice.pace}`} err={errOf("pace")}><input type="range" className="w-full" disabled={cloned} min={pMin} max={pMax} step={0.05} value={draft.voice.pace} onChange={(e) => edit((d) => { d.voice.pace = Number(e.target.value); })} /></Field>
              <Field t={`Pitch ${draft.voice.pitch}`} err={errOf("pitch")}><input type="range" className="w-full" disabled={cloned} min={tMin} max={tMax} step={0.05} value={draft.voice.pitch} onChange={(e) => edit((d) => { d.voice.pitch = Number(e.target.value); })} /></Field>
              <Field t="Temperature" err={errOf("temperature")}><input type="number" className={field} disabled={cloned} min={eMin} max={eMax} step={0.05} placeholder="Server default" value={draft.voice.temperature ?? ""} onChange={(e) => edit((d) => { d.voice.temperature = e.target.value === "" ? null : Number(e.target.value); })} /></Field>
            </div>
            <Field t="Sample text" err={errOf("sample_text")}><Textarea rows={2} value={draft.voice.sample_text} onChange={(e) => edit((d) => { d.voice.sample_text = e.target.value; })} /></Field>
            <div className="flex flex-wrap items-center gap-3 border-t border-border pt-3 text-sm">
              <Button size="sm" variant="secondary" onClick={() => void play()} loading={sampling} disabled={isNew || dirty || !version}>Play sample</Button>
              <span className="text-muted">{isNew ? "Save the bot first to hear it." : dirty ? "Save first: the sample plays the saved version." : <>Paid, and only plays when you click. {est == null ? `${sampleChars} characters; the cost shows once it has played.` : <>{sampleChars} characters, about <span className="tabular font-medium text-text">{rupees(est)}</span>.</>}</>}</span>
              {played && <span role="status" className="text-muted">Played {played.chars} characters for <span className="tabular font-medium text-text">{rupees(played.cost_inr)}</span>.</span>}
            </div>
          </Card>

          <Card className="space-y-3">
            <h3 className="text-sm font-semibold">Tone</h3>
            <Field t="Voice paragraph" err={errOf("voice")}><Textarea rows={4} value={t.voice} onChange={(e) => edit((d) => { d.tone.voice = e.target.value; })} /></Field>
            <div className="grid gap-3 sm:grid-cols-2">
              <Field t="Warmth" err={errOf("warmth")}><Select value={t.warmth} options={options.warmth ?? []} onChange={(v) => edit((d) => { d.tone.warmth = v; })} /></Field>
              <Field t="Formality" err={errOf("formality")}><Select value={t.formality} options={options.formality ?? []} onChange={(v) => edit((d) => { d.tone.formality = v; })} /></Field>
            </div>
            <Field t="Style rules (one per line)" err={errOf("style")}><Textarea rows={5} value={t.style.join("\n")} onChange={(e) => edit((d) => { d.tone.style = lines(e.target.value); })} /></Field>

            <div className="space-y-2">
              <h4 className="text-sm font-medium">Good examples</h4>
              {t.good_examples.map((g, i) => (
                <div key={i} className="space-y-1.5 rounded-input border border-border p-2">
                  <input className={field} aria-label="Customer says" placeholder="Customer says" value={g.customer} onChange={(e) => edit((d) => { d.tone.good_examples[i].customer = e.target.value; })} />
                  <input className={field} aria-label="What the reply does" placeholder="What the reply does" value={g.moves} onChange={(e) => edit((d) => { d.tone.good_examples[i].moves = e.target.value; })} />
                  <Textarea rows={2} aria-label="Reply" placeholder="Reply" value={g.reply} onChange={(e) => edit((d) => { d.tone.good_examples[i].reply = e.target.value; })} />
                  <Button size="sm" variant="ghost" onClick={() => edit((d) => { d.tone.good_examples.splice(i, 1); })}>Remove</Button>
                </div>
              ))}
              <Button size="sm" variant="secondary" onClick={() => edit((d) => { d.tone.good_examples.push({ customer: "", moves: "", reply: "" }); })}>Add a good example</Button>
              {errOf("good_examples") && <p role="alert" className="text-xs text-danger-fg">{errOf("good_examples")}</p>}
            </div>
            <div className="space-y-2">
              <h4 className="text-sm font-medium">Bad examples</h4>
              {t.bad_examples.map((b, i) => (
                <div key={i} className="space-y-1.5 rounded-input border border-border p-2">
                  <Textarea rows={2} aria-label="Reply" placeholder="Reply to avoid" value={b.reply} onChange={(e) => edit((d) => { d.tone.bad_examples[i].reply = e.target.value; })} />
                  <input className={field} aria-label="Why it is bad" placeholder="Why it is bad" value={b.why} onChange={(e) => edit((d) => { d.tone.bad_examples[i].why = e.target.value; })} />
                  <Button size="sm" variant="ghost" onClick={() => edit((d) => { d.tone.bad_examples.splice(i, 1); })}>Remove</Button>
                </div>
              ))}
              <Button size="sm" variant="secondary" onClick={() => edit((d) => { d.tone.bad_examples.push({ reply: "", why: "" }); })}>Add a bad example</Button>
              {errOf("bad_examples") && <p role="alert" className="text-xs text-danger-fg">{errOf("bad_examples")}</p>}
            </div>
          </Card>

          <div className="sticky bottom-0 flex flex-wrap items-end gap-3 border-t border-border bg-bg py-3">
            <Field t="Saved by"><input className={cn(field, "w-32")} value={by} onChange={(e) => setBy(e.target.value)} /></Field>
            <Field t="Note"><input className={cn(field, "w-64")} value={note} onChange={(e) => setNote(e.target.value)} placeholder="What changed" /></Field>
            <Button size="sm" loading={busy} disabled={isNew ? missing : !dirty} onClick={() => void save()}>{isNew ? "Create candidate" : "Save as new version"}</Button>
            {dirty && !isNew && <Button size="sm" variant="ghost" onClick={() => { setDraft(copy(base)); setMsg(null); setErrs([]); }}>Discard</Button>}
          </div>
        </div>

        {!isNew && versions && (
          <div className="space-y-4">
            <Card className="space-y-3">
              <h3 className="text-sm font-semibold">Versions</h3>
              <ul className="divide-y divide-border" aria-label="Versions">
                {versions.map((v, i) => {
                  const on = v.version === sel;
                  const rollback = liveIdx >= 0 && i > liveIdx;
                  return (
                    <li key={v.version} className={cn("space-y-1.5 py-2", on && "bg-accent-soft")}>
                      <button type="button" className="block w-full px-1 text-left" aria-current={on ? "true" : undefined} onClick={() => { setSel(v.version); setDraft(copy(v.content)); setMsg(null); setErrs([]); }}>
                        <span className="flex flex-wrap items-center gap-2"><span className="tabular text-sm font-semibold">{v.version}</span>{v.is_live && <StatusPill tone="success" className="normal-case">Live</StatusPill>}<LifecycleBadge status={v.status} /></span>
                        <span className="block truncate text-xs text-muted">{v.by ?? "—"}{v.created_at ? ` · ${new Date(v.created_at).toLocaleDateString("en-IN")}` : ""}{v.note ? ` · ${v.note}` : ""}</span>
                        {v.bump_reason && <span className="block truncate text-xs text-subtle">{v.bump_reason}</span>}
                      </button>
                      {on && !v.is_live && (
                        <div className="flex flex-wrap gap-2 px-1">
                          {v.status === "candidate" && <Button size="sm" variant="secondary" disabled={busy || dirty} onClick={() => void run(() => botsApi.markStable(id, v.version, note.trim() || "Marked stable from the console", by.trim() || "Ashwin"), `${v.version} is stable.`, v.version)}>Mark stable</Button>}
                          {isStable(v.status) && <Button size="sm" variant="secondary" disabled={busy || dirty} onClick={() => void run(() => botsApi.makeLive(id, v.version, by.trim() || "console", rollback), `${v.version} is live from the next call.`, v.version)}>{rollback ? "Rollback" : "Make live"}</Button>}
                        </div>
                      )}
                    </li>
                  );
                })}
              </ul>
              <p className="text-xs text-subtle">Only a stable version can go live. A call already in progress keeps its version.</p>
            </Card>
            {audit.length > 0 && (
              <Card className="space-y-2">
                <h3 className="text-sm font-semibold">Recent changes</h3>
                <ul className="divide-y divide-border text-xs text-muted">{audit.slice(0, 8).map((a, i) => <li key={`${a.at}-${i}`} className="py-1.5">{a.by ?? "—"} · <span className="tabular">{new Date(a.at).toLocaleString("en-IN")}</span></li>)}</ul>
              </Card>
            )}
          </div>
        )}
      </div>
    </PageContainer>
  );
}
