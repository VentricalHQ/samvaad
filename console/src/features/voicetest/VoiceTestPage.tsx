import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { PageHeader } from "@/components/PageHeader";
import { Button, ErrorState, Input, Skeleton } from "@/design-system";
import { cn } from "@/lib/cn";
import { type VtData, type VtResults, getVoiceTestApi } from "@/lib/voiceTest";
import { type Mine, mean1, ratedCount, scoreKey, shuffled } from "./model";

const RATER_KEY = "voice.voicetest.rater", SEED_KEY = "voice.voicetest.seed", mineKey = (r: string) => `voice.voicetest.mine.${r}`;
const read = (k: string) => { try { return localStorage.getItem(k); } catch { return null; } };
const write = (k: string, v: string) => { try { localStorage.setItem(k, v); } catch { /* storage unavailable */ } };
const readMine = (r: string): Mine => { try { const m = JSON.parse(read(mineKey(r)) ?? ""); return { scores: m.scores ?? {}, favourite: m.favourite ?? null }; } catch { return { scores: {}, favourite: null }; } };
const seed = () => { let s = read(SEED_KEY); if (!s) { s = Math.random().toString(36).slice(2); write(SEED_KEY, s); } return s; };

// Listen to six anonymous voices say the same six lines, rate how human each sounds (1 to 5), then pick a favourite. Results show after you have rated.
export function VoiceTestPage() {
  const api = useMemo(getVoiceTestApi, []);
  const [rater, setRater] = useState(() => read(RATER_KEY) ?? "");
  const [draft, setDraft] = useState("");
  const [data, setData] = useState<VtData | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [mine, setMine] = useState<Mine>(() => readMine(read(RATER_KEY) ?? ""));
  const [saveErr, setSaveErr] = useState<string | null>(null);
  const [results, setResults] = useState<VtResults | null>(null);
  const [resErr, setResErr] = useState<string | null>(null);
  const playing = useRef<HTMLAudioElement | null>(null);
  const order = useMemo(seed, []);

  const load = useCallback(() => { setError(null); api.load().then(setData, (e: Error) => setError(e)); }, [api]);
  useEffect(load, [load]);
  const loadResults = useCallback(() => { setResErr(null); api.results().then(setResults, (e: Error) => setResErr(e.message)); }, [api]);
  const rated = ratedCount(mine);
  useEffect(() => { if (rated > 0) loadResults(); }, [rated > 0, loadResults]); // eslint-disable-line react-hooks/exhaustive-deps

  const keep = (m: Mine) => { setMine(m); write(mineKey(rater), JSON.stringify(m)); };
  const rate = (letter: string, line: string, score: number) => {
    setSaveErr(null);
    const before = mine;
    keep({ ...mine, scores: { ...mine.scores, [scoreKey(letter, line)]: score } });
    api.rate(rater, letter, line, score).then(() => loadResults(), (e: Error) => { keep(before); setSaveErr(`Could not save that rating: ${e.message}`); });
  };
  const pick = (letter: string) => {
    setSaveErr(null);
    const before = mine;
    keep({ ...mine, favourite: letter });
    api.favourite(rater, letter).then(() => loadResults(), (e: Error) => { keep(before); setSaveErr(`Could not save your favourite: ${e.message}`); });
  };
  const onPlay = (el: HTMLAudioElement) => { if (playing.current && playing.current !== el) playing.current.pause(); playing.current = el; };
  const start = () => { const n = draft.trim(); if (!n) return; write(RATER_KEY, n); setRater(n); setMine(readMine(n)); };
  const switchRater = () => { try { localStorage.removeItem(RATER_KEY); } catch { /* ignore */ } setRater(""); setDraft(""); setResults(null); };

  const header = <PageHeader title="Voice test" description="Six voices, six lines. Rate how human each one sounds. The voices are anonymous: you only see letters." />;

  if (!rater) {
    return (
      <div className="mx-auto w-full max-w-[1100px] px-4 py-4 md:px-6">
        {header}
        <form onSubmit={(e) => { e.preventDefault(); start(); }} className="max-w-sm space-y-3 rounded-card border border-border bg-surface p-4">
          <label className="block text-sm"><span className="mb-1 block font-medium">Your name</span><Input value={draft} onChange={(e) => setDraft(e.target.value)} autoFocus placeholder="For example, Asha" /></label>
          <p className="text-xs text-muted">Your ratings are saved under this name, so you can come back and change them. You will see everyone's results once you have rated.</p>
          <Button type="submit" disabled={!draft.trim()}>Start</Button>
        </form>
      </div>
    );
  }

  const total = data ? data.lines.length * data.voices.length : 0;
  return (
    <div className="mx-auto w-full max-w-[1100px] px-4 py-4 md:px-6">
      {header}
      <div className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
        <span className="text-muted">Rating as <span className="font-medium text-text">{rater}</span></span>
        <button type="button" onClick={switchRater} className="text-xs text-accent hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">Not you?</button>
        {data && <span className="tabular ml-auto text-xs text-muted">{rated} of {total} rated</span>}
      </div>
      {api.isMock && <p role="status" className="mb-3 rounded-input border border-warning-fg/30 bg-warning-bg px-3 py-1.5 text-xs text-warning-fg">Mock data with no audio, kept in memory only. Open <code>/voice-test?mock=0</code> for the real one.</p>}
      {saveErr && <p role="alert" className="mb-3 rounded-input bg-danger-bg px-3 py-2 text-sm text-danger-fg">{saveErr}</p>}
      {error && <ErrorState error={error} onRetry={load} />}
      {!data && !error && <div className="space-y-3" aria-busy="true" aria-label="Loading the voice test"><Skeleton className="h-40 w-full" /><Skeleton className="h-40 w-full" /></div>}
      {data && (
        <div className="space-y-4">
          {data.lines.map((line, i) => (
            <section key={line.id} aria-label={`Line ${i + 1}`} className="rounded-card border border-border bg-surface p-4">
              <p className="text-xs text-subtle">Line {i + 1} of {data.lines.length}</p>
              <p className="mt-0.5 text-base font-medium">{line.text}</p>
              <ul className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                {shuffled(data.voices, `${order}${line.id}`, (v) => v.letter).map((v) => {
                  const cur = mine.scores[scoreKey(v.letter, line.id)];
                  const url = v.audio[line.id];
                  return (
                    <li key={v.letter} className="rounded-input border border-border bg-surface-2 p-3">
                      <div className="mb-2 flex items-center gap-2"><span className="tabular grid h-6 w-6 place-items-center rounded-pill bg-accent-soft text-xs font-semibold text-accent">{v.letter}</span><span className="text-xs text-muted">Voice {v.letter}</span></div>
                      {url ? <audio controls preload="none" src={url} onPlay={(e) => onPlay(e.currentTarget)} className="h-9 w-full" aria-label={`Voice ${v.letter}, line ${i + 1}`} /> : <p className="text-xs text-subtle">No audio for this one.</p>}
                      <div role="radiogroup" aria-label={`How human does voice ${v.letter} sound, 1 to 5`} className="mt-2 flex items-center gap-1">
                        {[1, 2, 3, 4, 5].map((n) => (
                          <button key={n} type="button" role="radio" aria-checked={cur === n} onClick={() => rate(v.letter, line.id, n)} className={cn("tabular h-8 w-8 rounded-input border text-sm font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring", cur === n ? "border-accent bg-accent text-white" : "border-border bg-surface text-muted hover:text-text")}>{n}</button>
                        ))}
                        <span className="ml-1 text-xs text-subtle">{cur ? "" : "1 robotic, 5 human"}</span>
                      </div>
                    </li>
                  );
                })}
              </ul>
            </section>
          ))}
          <section aria-label="Favourite voice" className="rounded-card border border-border bg-surface p-4">
            <h3 className="text-sm font-semibold">Pick your favourite voice</h3>
            <div role="radiogroup" aria-label="Favourite voice" className="mt-2 flex flex-wrap gap-2">
              {data.voices.map((v) => (
                <button key={v.letter} type="button" role="radio" aria-checked={mine.favourite === v.letter} onClick={() => pick(v.letter)} className={cn("tabular h-9 min-w-9 rounded-input border px-3 text-sm font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring", mine.favourite === v.letter ? "border-accent bg-accent text-white" : "border-border bg-surface text-muted hover:text-text")}>{v.letter}</button>
              ))}
            </div>
          </section>
          <section aria-label="Results" className="rounded-card border border-border bg-surface p-4">
            <div className="flex items-center gap-3"><h3 className="text-sm font-semibold">Results</h3>{results && <span className="tabular text-xs text-muted">{results.raters} rater{results.raters === 1 ? "" : "s"}</span>}{rated > 0 && <Button size="sm" variant="ghost" onClick={loadResults} className="ml-auto">Refresh</Button>}</div>
            {rated === 0 && <p className="mt-2 text-sm text-muted">Rate at least one clip to see everyone's results.</p>}
            {rated > 0 && resErr && <p role="alert" className="mt-2 text-sm text-danger-fg">Could not load the results: {resErr}</p>}
            {rated > 0 && results && (
              <div className="mt-3 overflow-x-auto rounded-input border border-border">
                <table className="w-full min-w-[22rem] text-sm">
                  <thead><tr className="border-b border-border bg-surface-2 text-left text-xs text-subtle"><th className="px-3 py-1.5 font-medium">Voice</th><th className="px-3 py-1.5 text-right font-medium">Mean (1 to 5)</th><th className="px-3 py-1.5 text-right font-medium">Ratings (n)</th><th className="px-3 py-1.5 text-right font-medium">Favourite of</th></tr></thead>
                  <tbody>{[...results.voices].sort((a, b) => a.letter.localeCompare(b.letter)).map((r) => (
                    <tr key={r.letter} className="border-b border-border last:border-0"><td className="tabular px-3 py-1.5 font-semibold">{r.letter}</td><td className="tabular px-3 py-1.5 text-right">{mean1(r.mean)}</td><td className="tabular px-3 py-1.5 text-right">{r.n}</td><td className="tabular px-3 py-1.5 text-right">{r.favourites}</td></tr>
                  ))}</tbody>
                </table>
              </div>
            )}
          </section>
        </div>
      )}
    </div>
  );
}
