import { useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Check } from "lucide-react";
import { ArrowLeft, FileText } from "lucide-react";
import { LifecycleBadge } from "@/components/LifecycleBadge";
import { MasterDetail } from "@/components/MasterDetail";
import { StateBanner } from "@/components/StateBanner";
import { PageHeader } from "@/components/PageHeader";
import { Button, StatusPill } from "@/design-system";
import { cn } from "@/lib/cn";
import { ScriptEditError, type EditProblem, type VersionDetail, type VersionList, type VersionStats } from "@/lib/script";
import { newestFirst } from "@/lib/semver";
import { getScriptApi } from "@/lib/scriptApi";
import { useMedia } from "@/lib/useMedia";
import { ChangesPane } from "./ChangesPane";
import { LinesTable } from "./LinesTable";
import { RepliesLibrary } from "./RepliesLibrary";
import { ScorecardTable } from "./ScorecardTable";
import { MakeLiveDrawer } from "./MakeLiveDrawer";
import { MarkStableDrawer } from "./MarkStableDrawer";
import { SaveDrawer } from "./SaveDrawer";
import { StatsStrip } from "./StatsStrip";
import { SlotToggle, SlotViewContext, type SlotView } from "./Bits";
import { VersionsPane } from "./VersionsPane";
import { type Edits, changesFor, touchesLocked, whenText } from "./model";

const TABS = [["lines", "Lines"], ["replies", "Replies library"], ["changes", "Changes"], ["scorecard", "Scorecard"]] as const;
type Tab = (typeof TABS)[number][0];

export function ScriptPage() {
  const api = useMemo(getScriptApi, []);
  const [params, setParams] = useSearchParams();
  const tab: Tab = (TABS.find(([k]) => k === params.get("tab"))?.[0]) ?? "lines";
  const [slotView, setSlotView] = useState<SlotView>("both"); // how gender slots read
  const [list, setList] = useState<VersionList | null>(null);
  const [detail, setDetail] = useState<VersionDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [edits, setEdits] = useState<Edits>({});
  const [unlocked, setUnlocked] = useState<Set<string>>(new Set());
  const [problems, setProblems] = useState<EditProblem[]>([]);
  const [saving, setSaving] = useState(false);
  const [saveOpen, setSaveOpen] = useState(false);
  const [notice, setNotice] = useState<{ kind: "saved" | "conflict" | "live"; version: string; text?: string } | null>(null);
  const [stableTarget, setStableTarget] = useState<string | null>(null);
  const [liveTarget, setLiveTarget] = useState<{ v: string; rollback: boolean } | null>(null);
  const [stats, setStats] = useState<Map<string, VersionStats>>(new Map());
  const [stableOnly, setStableOnly] = useState(false);
  const desktop = useMedia("(min-width: 1024px)");

  const loadList = useCallback(() => api.versions().then((l) => { const sorted = { ...l, versions: newestFirst(l.versions, (v) => v.version, (v) => v.created_at) }; setList(sorted); return sorted; }, (e: Error) => { setError(e.message); return null; }), [api]);
  useEffect(() => { void loadList(); }, [loadList]);
  useEffect(() => { api.stats().then((r) => setStats(new Map((r ?? []).map((x) => [x.version, x]))), () => setStats(new Map())); }, [api]);

  // The selection lives in the URL (?v=). On desktop the latest is open by default; on a phone the list comes first.
  const selected = params.get("v") ?? (desktop ? list?.latest ?? null : null);
  useEffect(() => {
    setDetail(null);
    if (!selected) return;
    api.version(selected).then(setDetail, (e: Error) => setError(e.message));
  }, [api, selected]);

  const lines = useMemo(() => detail?.groups.flatMap((g) => g.lines) ?? [], [detail]);
  const changes = useMemo(() => changesFor(lines, edits), [lines, edits]);
  const isLatest = !!list && !!detail && detail.version === list.latest;
  const canEdit = !!list?.editable && isLatest;
  const dirty = changes.length > 0;

  const go = (patch: Record<string, string | null>) => setParams((p) => { const n = new URLSearchParams(p); for (const [k, v] of Object.entries(patch)) v === null ? n.delete(k) : n.set(k, v); return n; }, { replace: true });
  const discard = () => { setEdits({}); setUnlocked(new Set()); setProblems([]); };
  const leaveOk = () => !dirty || window.confirm(`Discard ${changes.length} unsaved change${changes.length === 1 ? "" : "s"}?`);
  const open = (v: string) => { if (!leaveOk()) return; discard(); setNotice(null); go({ v, tab: null }); };

  const save = async (note: string, author: string, confirmLocked: boolean) => {
    if (!detail) return;
    setSaving(true); setProblems([]);
    try {
      const m = await api.edit({ base_version: detail.version, changes, note, author, confirm_locked: confirmLocked });
      discard(); setSaveOpen(false);
      await loadList();
      setNotice({ kind: "saved", version: m.version });
      go({ v: m.version });
    } catch (e) {
      if (e instanceof ScriptEditError && e.code === "invalid") { setProblems(e.problems); setSaveOpen(false); setNotice(null); }
      else if (e instanceof ScriptEditError && e.code === "conflict") { setSaveOpen(false); setNotice({ kind: "conflict", version: e.latest ?? "" }); }
      else if (e instanceof ScriptEditError && e.code === "read_only") { setSaveOpen(false); setList((l) => (l ? { ...l, editable: false } : l)); setNotice(null); }
      else setNotice({ kind: "conflict", version: "", text: (e as Error).message });
    } finally { setSaving(false); }
  };

  const reloadLatest = async () => { discard(); setNotice(null); const l = await loadList(); if (l) go({ v: l.latest }); };
  const afterLive = async (v: string) => { setLiveTarget(null); await loadList(); setNotice({ kind: "live", version: v }); setDetail((d) => (d && d.version === v ? { ...d, is_live: true } : d)); };

  if (error && !list) return <div className="mx-auto max-w-[1600px] p-6"><p role="alert" className="rounded-card border border-danger-fg/30 bg-danger-bg p-4 text-sm text-danger-fg">Could not load the script: {error}</p></div>;

  const unsaved = dirty ? `${changes.length} unsaved` : null;
  // No call may use a draft: only a stable version can go live. (An older server sends no status; then nothing is blocked here.)
  const notStable = !!detail?.status && detail.status !== "stable";
  const canLive = !!list?.editable && !!detail && !detail.is_live && !dirty && (detail.can_make_live ?? !notStable);
  const canMarkStable = !!list?.editable && !!detail && detail.status === "candidate" && !dirty;
  const afterStable = async (v: string) => { setStableTarget(null); await loadList(); setDetail((d) => (d && d.version === v ? { ...d, status: "stable" } : d)); };
  const rollback = !!list && !!detail && list.versions.findIndex((v) => v.version === detail.version) > list.versions.findIndex((v) => v.is_live);

  const header = (
    <PageHeader
      title="Script"
      description="What Pari says, by stage. Edit, save as a new version, then make it live."
      actions={<>
        {unsaved && <span className="tabular text-xs text-accent">{unsaved}</span>}
        {dirty && <Button variant="ghost" size="sm" onClick={discard}>Discard</Button>}
        <Button size="sm" disabled={!canEdit || !dirty} onClick={() => { setNotice(null); setSaveOpen(true); }}>Save</Button>
        {canMarkStable && <Button size="sm" variant="secondary" onClick={() => detail && setStableTarget(detail.version)}>Mark stable…</Button>}
        <Button size="sm" variant="secondary" disabled={!canLive} title={dirty ? "Save your changes first" : detail?.is_live ? "This version is already live" : notStable ? (detail?.status === "candidate" ? "Only a stable script can go live. Mark it stable first." : `Only a stable script can go live. This one is ${detail?.status}: it must pass the checks (candidate), then be marked stable after test calls.`) : undefined} onClick={() => detail && setLiveTarget({ v: detail.version, rollback })}>{rollback ? "Roll back to this" : "Make live"}</Button>
      </>}
    >
      {api.isMock && <p role="status" className="mb-3 rounded-input border border-warning-fg/30 bg-warning-bg px-3 py-1.5 text-xs text-warning-fg">Mock data: a built-in fake script, not the server. Open <code>/script?mock=0</code> for the real one.</p>}
      {list && (() => {
        const liveV = list.versions.find((v) => v.is_live);
        return (
          <StateBanner icon={FileText} tone={liveV?.status === "stable" ? "success" : "info"}
            title={<>Script <span className="tabular">{list.live}</span> is live{liveV?.status ? ` (${liveV.status})` : ""}</>}
            detail={!list.editable ? "Editing is enabled after the database is connected. You can still browse versions, compare them and play lines." : list.latest !== list.live ? `${list.latest} is newer than the live script. Review it, then make it live.` : "Edit a line, save it as a new version, then make that version live. Saving never changes calls."} />
        );
      })()}
    </PageHeader>
  );

  const banner = "rounded-input border px-3 py-2 text-sm";
  const right = !selected ? null : !detail ? <p className="text-sm text-muted">Loading the script…</p> : (
    <div className="space-y-4">
      <div>
        <button type="button" onClick={() => { if (leaveOk()) { discard(); go({ v: null, tab: null }); } }} className="mb-2 inline-flex items-center gap-1.5 text-sm font-medium text-accent hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring lg:hidden"><ArrowLeft className="h-4 w-4" aria-hidden />All versions</button>
        <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
          <h3 className="text-lg font-semibold leading-tight"><span className="text-muted">Script</span> <span className="tabular">{detail.version}</span></h3>
          {detail.is_live && <StatusPill tone="success" className="normal-case">Live</StatusPill>}
          <LifecycleBadge status={detail.status} />
          {isLatest && <StatusPill tone="info" className="normal-case">Latest</StatusPill>}
          <span className="tabular ml-auto text-xs text-subtle">{detail.author} · {whenText(detail.created_at)}</span>
        </div>
        {(detail.bump_reason || detail.note) && <p className="mt-1 text-sm">{detail.note}{detail.note && detail.bump_reason ? " · " : ""}<span className="text-muted">{detail.bump_reason}</span></p>}
      </div>

      {list && !list.editable && <p role="status" className={`${banner} border-border bg-surface-2 text-muted`}>The script is read-only for now: editing is enabled after the database is connected. You can still browse versions, compare them and play lines.</p>}
      {list && list.editable && !isLatest && tab === "lines" && (
        <p role="status" className={`${banner} flex flex-wrap items-center gap-2 border-border bg-surface-2 text-muted`}>Viewing {detail.version}. Only the latest version ({list.latest}) can be edited.<Button size="sm" variant="secondary" onClick={() => open(list.latest)}>Open {list.latest}</Button></p>
      )}
      {notice?.kind === "saved" && <p role="status" className={`${banner} flex flex-wrap items-center gap-2 border-success-fg/30 bg-success-bg text-success-fg`}><Check className="h-4 w-4" aria-hidden />Saved as {notice.version}. Calls are not changed. It must pass the checks (candidate) and then be marked stable before it can go live.</p>}
      {notice?.kind === "live" && <p role="status" className={`${banner} flex items-center gap-2 border-success-fg/30 bg-success-bg text-success-fg`}><Check className="h-4 w-4" aria-hidden />{notice.version} is live. New calls use it.</p>}
      {notice?.kind === "conflict" && (
        <p role="alert" className={`${banner} flex flex-wrap items-center gap-2 border-danger-fg/30 bg-danger-bg text-danger-fg`}>
          {notice.text ?? `A newer version (${notice.version}) was saved by someone else. Your unsaved edits would overwrite it, so reload and redo them.`}
          {!notice.text && <Button size="sm" variant="secondary" onClick={reloadLatest}>Reload {notice.version}</Button>}
        </p>
      )}
      {problems.length > 0 && <p role="alert" className={`${banner} border-danger-fg/30 bg-danger-bg text-danger-fg`}>Nothing was saved. Fix the {problems.length} line{problems.length === 1 ? "" : "s"} marked below and save again.</p>}

      <StatsStrip stats={stats.get(detail.version)} />

      <div className="flex justify-end"><SlotToggle value={slotView} onChange={setSlotView} /></div>
      <div role="tablist" aria-label="Script sections" className="flex gap-1 border-b border-border">
        {TABS.map(([k, label]) => (
          <button key={k} role="tab" type="button" aria-selected={tab === k} onClick={() => go({ tab: k === "lines" ? null : k })} className={cn("-mb-px rounded-t-input border-b-2 px-3 py-2 text-sm font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring", tab === k ? "border-accent text-accent" : "border-transparent text-muted hover:text-text")}>{label}</button>
        ))}
      </div>

      {tab === "lines" && <LinesTable api={api} groups={detail.groups} edits={edits} onEdits={setEdits} editable={canEdit} problems={problems} changes={detail.changes} unlocked={unlocked} onUnlock={(id) => setUnlocked((s) => new Set(s).add(id))} />}
      {tab === "replies" && <RepliesLibrary major={Number.parseInt(detail.version, 10) || null} />}
      {tab === "scorecard" && <ScorecardTable version={detail.version} />}
      {tab === "changes" && list && <ChangesPane api={api} version={detail} versions={list.versions} />}
    </div>
  );

  return (
    <SlotViewContext.Provider value={slotView}>
      <MasterDetail
        header={header}
        selected={!!selected}
        listWidth={340}
        list={list ? <VersionsPane versions={list.versions} selected={detail?.version ?? selected} onSelect={open} stats={stats} stableOnly={stableOnly} onStableOnly={setStableOnly} /> : <p className="text-sm text-muted">Loading the versions…</p>}
        detail={right}
        empty={<div className="flex h-full min-h-[320px] flex-col items-center justify-center rounded-card border border-dashed border-border bg-surface px-6 py-16 text-center"><FileText className="mb-3 h-7 w-7 text-subtle" aria-hidden /><p className="text-sm font-medium">Select a version</p><p className="mt-1 max-w-sm text-sm text-muted">Pick one on the left to read or edit its lines.</p></div>}
      />
      <SaveDrawer api={api} base={detail?.version ?? ""} open={saveOpen} changes={changes} locked={touchesLocked(lines, changes)} busy={saving} onClose={() => setSaveOpen(false)} onSave={save} />
      <MarkStableDrawer api={api} target={stableTarget} onClose={() => setStableTarget(null)} onDone={afterStable} />
      {list && <MakeLiveDrawer api={api} live={list.live} target={liveTarget?.v ?? null} rollback={liveTarget?.rollback ?? false} onClose={() => setLiveTarget(null)} onDone={afterLive} />}
    </SlotViewContext.Provider>
  );
}
