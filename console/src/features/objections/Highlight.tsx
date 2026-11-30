import { highlightSegments } from "./model";

// Text with the matching words marked.
export function Highlight({ text, query, ranges }: { text: string; query: string; ranges?: readonly [number, number][] }) {
  return (
    <>
      {highlightSegments(text, query, ranges).map((s, i) =>
        s.hit ? <mark key={i} className="rounded-sm bg-warning-bg px-0.5 text-warning-fg">{s.text}</mark> : <span key={i}>{s.text}</span>,
      )}
    </>
  );
}
