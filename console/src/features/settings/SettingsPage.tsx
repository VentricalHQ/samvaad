import { useCallback, useEffect, useState } from "react";
import { Button, Card, ErrorState, Skeleton } from "@/design-system";
import { PageContainer } from "@/components/PageContainer";
import { PageHeader } from "@/components/PageHeader";
import { Switch } from "@/components/Switch";
import { cn } from "@/lib/cn";
import { fetchPersonas, type PersonaList } from "@/lib/personas";
import { GROUPS, LABEL, SettingsError, changesOf, settingsApi, valueText, type AuditRow, type Setting, type SettingError, type Settings } from "@/lib/settings";

const field = "h-8 rounded-input border border-border bg-surface px-2 text-sm text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60";

// One setting: a choice with its availability and cost, a switch, a number or (the persona) a pick from the personas.
function Control({ k, s, value, onChange, personas, errors }: { k: string; s: Setting; value: unknown; onChange: (v: unknown) => void; personas: PersonaList | null; errors: SettingError[] }) {
  const mine = errors.filter((e) => e.key === k);
  let body: React.ReactNode;
  if (s.options?.length) {
    body = (
      <div role="radiogroup" aria-label={LABEL[k] ?? k} className="space-y-1">
        {s.options.map((o) => (
          <label key={String(o.value)} className={cn("flex items-start gap-2 rounded-input px-2 py-1.5 text-sm", o.available ? "cursor-pointer hover:bg-surface-2" : "cursor-not-allowed opacity-60", value === o.value && "bg-accent-soft")}>
            <input type="radio" name={k} className="mt-1" checked={value === o.value} disabled={!o.available} onChange={() => onChange(o.value)} />
            <span className="min-w-0">
              <span className="font-medium">{o.label}</span>
              {o.cost_note && <span className="ml-2 text-xs text-muted">{o.cost_note}</span>}
              {!o.available && o.reason && <span className="block text-xs text-warning-fg">Not available: {o.reason}</span>}
            </span>
          </label>
        ))}
      </div>
    );
  } else if (s.type === "bool") {
    body = <Switch on={value === true} onChange={onChange} label={LABEL[k] ?? k} hint={value === true ? "on" : "off"} />;
  } else if (k === "default_persona" && personas) {
    body = <select aria-label="Persona" value={String(value ?? "")} onChange={(e) => onChange(e.target.value)} className={field}>{personas.personas.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select>;
  } else if (s.type === "int" || s.type === "float") {
    body = <input type="number" aria-label={LABEL[k] ?? k} value={typeof value === "number" ? value : ""} min={s.min} max={s.max} step={s.type === "int" ? 1 : 0.1} onChange={(e) => onChange(e.target.value === "" ? undefined : s.type === "int" ? Math.round(Number(e.target.value)) : Number(e.target.value))} className={cn(field, "w-28")} />;
  } else {
    body = <span className="text-sm text-muted">{valueText(s, value)}</span>;
  }
  return (
    <div className="space-y-1">
      {s.type !== "bool" && <p className="text-sm font-medium">{LABEL[k] ?? k}</p>}
      {body}
      {mine.map((e) => <p key={e.code + e.reason} role="alert" className="text-xs text-danger-fg">{e.reason}</p>)}
      {s.active === false && <p className="text-xs text-warning-fg">Saved, but not active yet: calls do not use it.</p>}
      {s.source && s.source !== "settings" && <p className="text-xs text-subtle">{s.source === "env" ? "Not saved here: using the server's configuration." : "Not saved here: using the built-in default."}</p>}
      {s.updated_by && <p className="text-xs text-subtle">Last changed by {s.updated_by}{s.updated_at ? ` · ${new Date(s.updated_at).toLocaleString("en-IN")}` : ""}</p>}
    </div>
  );
}

// Settings: how calls are heard, written and spoken, and what a new call starts with. Saving applies from the next call.
export function SettingsPage() {
  const [saved, setSaved] = useState<Settings | null>(null);
  const [draft, setDraft] = useState<Record<string, unknown>>({});
  const [audit, setAudit] = useState<AuditRow[] | null>(null);
  const [personas, setPersonas] = useState<PersonaList | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [by, setBy] = useState("console");
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState<SettingError[]>([]);
  const [done, setDone] = useState(false);

  const load = useCallback(() => {
    setError(null);
    settingsApi.get().then((s) => { setSaved(s); setDraft({}); }, (e: Error) => setError(e));
    settingsApi.audit().then(setAudit, () => setAudit([]));
  }, []);
  useEffect(load, [load]);
  useEffect(() => { void fetchPersonas().then(setPersonas); }, []);

  const changes = saved ? changesOf(saved, draft) : {};
  const n = Object.keys(changes).length;
  const save = async () => {
    setBusy(true); setErrors([]);
    try {
      setSaved(await settingsApi.put(changes, by.trim() || "console"));
      setDraft({}); setConfirming(false); setDone(true);
      settingsApi.audit().then(setAudit, () => undefined);
    } catch (e) {
      setErrors(e instanceof SettingsError ? e.errors : []);
      setError(e instanceof SettingsError && e.errors.length ? null : e as Error);
      setConfirming(false);
    } finally { setBusy(false); }
  };

  return (
    <PageContainer className="w-full space-y-6">
      <PageHeader title="Settings" description="How calls are heard, written and spoken, and what a new call starts with. A change applies from the next call." />
      {error ? <ErrorState error={error} onRetry={load} /> : !saved ? <Skeleton className="h-64 w-full" /> : (
        <>
          {errors.length > 0 && <p role="alert" className="rounded-card border border-danger-fg/30 bg-danger-bg px-4 py-2 text-sm text-danger-fg">Nothing was saved. {errors.filter((e) => !(e.key in saved)).map((e) => e.reason).join("; ") || `Fix ${errors.length === 1 ? "the setting" : "the settings"} marked below.`}</p>}
          <div className="grid gap-4 lg:grid-cols-2">
            {GROUPS.map((g) => {
              const keys = g.keys.filter(([k]) => k in saved);
              if (!keys.length) return null;
              return (
                <Card key={g.title} className="space-y-4">
                  <div><h3 className="text-sm font-semibold">{g.title}</h3>{g.hint && <p className="text-xs text-muted">{g.hint}</p>}</div>
                  {keys.map(([k]) => <Control key={k} k={k} s={saved[k]} value={k in draft ? draft[k] : saved[k].value} onChange={(v) => { setDraft({ ...draft, [k]: v }); setDone(false); }} personas={personas} errors={errors} />)}
                </Card>
              );
            })}
          </div>

          <div className="sticky bottom-0 -mx-1 flex flex-wrap items-center gap-3 border-t border-border bg-bg px-1 py-3">
            {confirming ? (
              <>
                <p className="text-sm">Save {n} change{n === 1 ? "" : "s"}? <span className="text-muted">They apply from the next call: {Object.entries(changes).map(([k, v]) => `${LABEL[k] ?? k} → ${valueText(saved[k], v)}`).join(", ")}.</span></p>
                <label className="inline-flex items-center gap-2 text-sm text-muted">Saved by<input value={by} onChange={(e) => setBy(e.target.value)} className={cn(field, "w-32")} /></label>
                <Button size="sm" loading={busy} onClick={() => void save()}>Confirm</Button>
                <Button size="sm" variant="ghost" disabled={busy} onClick={() => setConfirming(false)}>Cancel</Button>
              </>
            ) : (
              <>
                <Button size="sm" disabled={n === 0} onClick={() => setConfirming(true)}>Save{n > 0 ? ` ${n} change${n === 1 ? "" : "s"}` : ""}</Button>
                {n > 0 && <Button size="sm" variant="ghost" onClick={() => { setDraft({}); setErrors([]); }}>Discard</Button>}
                {done && <span role="status" className="text-sm text-success-fg">Saved. It applies from the next call.</span>}
              </>
            )}
          </div>

          <Card className="space-y-2">
            <h3 className="text-sm font-semibold">Recent changes</h3>
            {!audit ? <Skeleton className="h-16 w-full" /> : audit.length === 0 ? <p className="text-sm text-muted">No changes yet.</p> : (
              <ul className="divide-y divide-border text-sm">
                {audit.slice(0, 10).map((a, i) => (
                  <li key={`${a.at}-${a.key}-${i}`} className="flex flex-wrap items-baseline gap-x-2 py-1.5">
                    <span className="font-medium">{LABEL[a.key] ?? a.key}</span>
                    <span className="text-muted">{valueText(saved[a.key], a.old)} → {valueText(saved[a.key], a.new)}</span>
                    <span className="tabular ml-auto text-xs text-subtle">{a.by ?? "—"} · {new Date(a.at).toLocaleString("en-IN")}</span>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </>
      )}
    </PageContainer>
  );
}
