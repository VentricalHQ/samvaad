import { useEffect, useRef, useState } from "react";
import { Loader2, Search, X } from "lucide-react";
import { StatusPill } from "@/design-system";
import { cn } from "@/lib/cn";
import type { ObjectionsApi, ObjEntry, SearchHit } from "@/lib/objections";
import { useDebounced } from "@/lib/useDebounced";
import { Highlight } from "./Highlight";
import { KINDS, sourceLabel, typeLabel } from "./model";

const kindTitle = (k: string) => KINDS.find((x) => x.kind === k)?.title ?? k;

// The page's main control: type a phrase and get the closest entries across every type and kind,
// ranked by similarity. Debounced; an empty query shows nothing. Choosing a result jumps to it in place.
export function SearchBar({ api, onJump }: { api: ObjectionsApi; onJump: (e: ObjEntry) => void }) {
  const [q, setQ] = useState("");
  const query = useDebounced(q.trim(), 250);
  const [hits, setHits] = useState<SearchHit[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [active, setActive] = useState(0);
  const latest = useRef(0);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!query) { setHits(null); setError(null); setBusy(false); return; }
    const id = ++latest.current;
    setBusy(true);
    setError(null);
    api.search(query, 20).then(
      (r) => { if (id === latest.current) { setHits(r); setActive(0); setBusy(false); } },
      (e: Error) => { if (id === latest.current) { setError(e.message); setHits(null); setBusy(false); } },
    );
  }, [query, api]);

  const clear = () => { setQ(""); setHits(null); setError(null); input.current?.focus(); };
  const choose = (h: SearchHit) => { onJump(h.entry); setQ(""); setHits(null); };
  const open = q.trim().length > 0;

  return (
    <div className="relative" role="search">
      <div className="relative">
        <Search className="pointer-events-none absolute left-4 top-1/2 h-5 w-5 -translate-y-1/2 text-subtle" aria-hidden />
        <input
          ref={input}
          value={q}
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Escape") clear();
            else if (e.key === "ArrowDown" && hits?.length) { e.preventDefault(); setActive((a) => Math.min(hits.length - 1, a + 1)); }
            else if (e.key === "ArrowUp" && hits?.length) { e.preventDefault(); setActive((a) => Math.max(0, a - 1)); }
            else if (e.key === "Enter" && hits?.[active]) { e.preventDefault(); choose(hits[active]); }
          }}
          placeholder="Search objections, phrases or answers…"
          aria-label="Search objections, phrases or answers"
          aria-controls="objection-search-results"
          aria-expanded={open}
          autoComplete="off"
          className="h-12 w-full rounded-card border border-border bg-surface pl-12 pr-12 text-md text-text shadow-e-sm placeholder:text-subtle focus-visible:border-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/50"
        />
        <span className="absolute right-3 top-1/2 -translate-y-1/2">
          {busy ? <Loader2 className="h-4 w-4 animate-spin text-subtle" aria-label="Searching" /> : q ? (
            <button type="button" onClick={clear} aria-label="Clear search" className="rounded-md p-1 text-subtle hover:bg-surface-2 hover:text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
              <X className="h-4 w-4" />
            </button>
          ) : null}
        </span>
      </div>

      {open && (
        <div id="objection-search-results" className="mt-2 overflow-hidden rounded-card border border-border bg-surface shadow-e-md" aria-live="polite">
          {error ? (
            <p role="alert" className="px-4 py-3 text-sm text-danger-fg">Search failed: {error}</p>
          ) : hits === null ? (
            <p className="px-4 py-3 text-sm text-subtle">Searching…</p>
          ) : hits.length === 0 ? (
            <p className="px-4 py-3 text-sm text-muted">Nothing similar to “{query}”.</p>
          ) : (
            <ul role="listbox" aria-label="Search results" className="max-h-[60vh] divide-y divide-border overflow-y-auto">
              {hits.map((h, i) => (
                <li key={h.entry.id} role="option" aria-selected={i === active}>
                  <button
                    type="button"
                    onClick={() => choose(h)}
                    onMouseEnter={() => setActive(i)}
                    className={cn("flex w-full flex-col gap-1.5 px-4 py-3 text-left transition-colors focus-visible:outline-none focus-visible:bg-surface-2", i === active ? "bg-surface-2" : "hover:bg-surface-2")}
                  >
                    <span className="break-words text-sm text-text"><Highlight text={h.entry.text} query={query} ranges={h.highlights} /></span>
                    <span className="flex flex-wrap items-center gap-1.5">
                      <StatusPill tone="info" className="normal-case">{typeLabel(h.entry.type)}</StatusPill>
                      <StatusPill tone="neutral" className="normal-case">{kindTitle(h.entry.kind)}</StatusPill>
                      <StatusPill tone={h.entry.status === "suggested" ? "warning" : "success"} className="normal-case">{h.entry.status === "suggested" ? "Suggested" : "Approved"}</StatusPill>
                      <span className="text-xs text-subtle">{sourceLabel(h.entry)}</span>
                      <span className="tabular ml-auto text-xs text-subtle" title="Similarity">{Math.round(h.score * 100)}% match</span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
