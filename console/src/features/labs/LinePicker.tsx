import { useMemo, useState } from "react";
import { Input } from "@/design-system";
import type { LineOption } from "@/lib/labs";

// Pick approved lines of a script, in order. The first one picked is shown first everywhere (for Choose it stands in for the controller's own pick).
export function LinePicker({ lines, picked, onChange, max, label }: { lines: LineOption[]; picked: string[]; onChange: (ids: string[]) => void; max: number; label: string }) {
  const [q, setQ] = useState("");
  const shown = useMemo(() => { const n = q.trim().toLowerCase(); return n ? lines.filter((l) => l.id.includes(n) || l.text.toLowerCase().includes(n)) : lines; }, [lines, q]);
  const toggle = (id: string) => onChange(picked.includes(id) ? picked.filter((x) => x !== id) : picked.length < max ? [...picked, id] : picked);
  return (
    <fieldset className="min-w-0 space-y-2">
      <legend className="text-sm font-medium">{label} <span className="font-normal text-muted">({picked.length} of {max})</span></legend>
      {picked.length > 0 && <ol className="flex flex-wrap gap-1.5">{picked.map((id, i) => <li key={id}><button type="button" onClick={() => toggle(id)} title="Remove" className="rounded-pill border border-border bg-surface-2 px-2 py-0.5 text-xs hover:bg-surface">{i + 1}. {id} ×</button></li>)}</ol>}
      <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search lines by id or words" aria-label="Search lines" />
      <ul className="max-h-56 space-y-0.5 overflow-y-auto rounded-input border border-border p-1 text-sm">
        {shown.map((l) => (
          <li key={l.id}>
            <label className="flex cursor-pointer items-start gap-2 rounded px-1.5 py-1 hover:bg-surface-2">
              <input type="checkbox" className="mt-1" checked={picked.includes(l.id)} disabled={!picked.includes(l.id) && picked.length >= max} onChange={() => toggle(l.id)} />
              <span className="min-w-0"><span className="block font-mono text-xs text-muted">{l.id}</span><span lang="hi" className="block truncate">{l.text}</span></span>
            </label>
          </li>
        ))}
        {shown.length === 0 && <li className="px-2 py-1 text-muted">No line matches.</li>}
      </ul>
    </fieldset>
  );
}
