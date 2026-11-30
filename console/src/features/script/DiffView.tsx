import { cn } from "@/lib/cn";
import type { Diff } from "@/lib/script";
import { PlaceholderText } from "./Bits";
import { moodLabel, splitVariant } from "./model";

const Row = ({ sign, text }: { sign: "+" | "-"; text: string }) => {
  const { mood, text: t } = splitVariant(text);
  return (
    <div className={cn("flex gap-2 rounded-input px-2 py-1 text-sm", sign === "+" ? "bg-success-bg text-success-fg" : "bg-danger-bg text-danger-fg")}>
      <span aria-label={sign === "+" ? "Added" : "Removed"} className="select-none font-mono">{sign}</span>
      <span className="min-w-0 flex-1 break-words">{mood && <span className="mr-1.5 text-xs opacity-80">{moodLabel(mood)}</span>}<PlaceholderText text={t} /></span>
    </div>
  );
};

// What changed between two versions, line by line: removed in red, added in green.
export function DiffView({ diff }: { diff: Diff }) {
  const n = diff.added.length + diff.removed.length + diff.changed.length;
  if (!n) return <p className="text-sm text-muted">No differences between {diff.a} and {diff.b}.</p>;
  return (
    <div className="space-y-3">
      <p className="text-xs text-muted"><span className="tabular">{n}</span> line{n === 1 ? "" : "s"} differ: {diff.a} → {diff.b}</p>
      {diff.changed.map((c) => (
        <div key={c.id} className="space-y-1"><code className="font-mono text-xs text-subtle">{c.id}</code>{c.removed.map((t) => <Row key={`-${t}`} sign="-" text={t} />)}{c.added.map((t) => <Row key={`+${t}`} sign="+" text={t} />)}</div>
      ))}
      {diff.added.map((l) => (
        <div key={l.id} className="space-y-1"><code className="font-mono text-xs text-subtle">{l.id} <span className="font-sans">(new line)</span></code>{l.variants.map((t) => <Row key={t} sign="+" text={t} />)}</div>
      ))}
      {diff.removed.map((l) => <div key={l.id} className="space-y-1"><code className="font-mono text-xs text-subtle">{l.id} <span className="font-sans">(line removed)</span></code></div>)}
    </div>
  );
}
