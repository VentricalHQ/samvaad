import { Card } from "@/design-system";
import { lineName } from "@/lib/lineNames";
import { reviewOf } from "@/lib/judgement";
import type { SavedCall } from "@/lib/types";

const pct = (n: number | null) => (n == null ? "–" : `${n % 1 === 0 ? n : n.toFixed(1)}%`);
const clip = (s: string) => (s.length > 70 ? `${s.slice(0, 70)}…` : s);

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return <div title={hint}><div className="tabular text-xl font-semibold leading-tight">{value}</div><div className="text-xs text-subtle">{label}</div></div>;
}

// How Samvaad judged the bot in this call: how often its reply chooser agreed with the line the bot picked, where it did not
// (the bot said X, Samvaad preferred Y), and how its intent reading compares with what the controller took each customer line for.
// Samvaad only records these readings; it never changes what the bot says.
export function SamvadReview({ call, onOpenTurn }: { call: SavedCall; onOpenTurn: (index: number) => void }) {
  const r = reviewOf(call.turns.map((t, i) => ({ ...t, index: i })));
  const text = (i: number) => call.turns[i]?.text ?? "";
  if (r.judged === 0 && r.intent.n === 0) {
    return <Card><p className="text-sm text-muted">No Samvaad readings were saved for this call (it may be older than the reply chooser, or the chooser was off).</p></Card>;
  }
  return (
    <div className="space-y-4">
      <Card className="space-y-4">
        <h3 className="text-sm font-semibold">Reply chooser: did Samvaad agree with the bot?</h3>
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
          <Stat label="Agreement" value={pct(r.pct)} hint="Turns where Samvaad's top pick was the line the bot chose" />
          <Stat label="Turns judged" value={String(r.judged)} />
          <Stat label="Disagreements" value={String(r.disagreements.length)} />
          <Stat label="Only guessing" value={String(r.guessing)} hint="Turns where Samvaad had little to go on" />
        </div>
        {r.disagreements.length === 0 ? (
          <p className="text-sm text-muted">Samvaad would have picked the same line every time.</p>
        ) : (
          <ul className="divide-y divide-border rounded-input border border-border" aria-label="Disagreements">
            {r.disagreements.map((d) => (
              <li key={d.customerIndex} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2 text-sm">
                <span className="min-w-0 flex-1">
                  <span className="text-muted">After “{clip(text(d.customerIndex))}”</span><br />
                  The bot said <span className="font-medium">{lineName(d.bot)}</span> → Samvaad preferred <span className="font-medium">{lineName(d.preferred)}</span>{d.score != null && <span className="tabular text-subtle"> ({d.score.toFixed(2)})</span>}
                  {d.guess && <span className="text-subtle"> · only guessing</span>}
                </span>
                <button type="button" onClick={() => onOpenTurn(d.botIndex ?? d.customerIndex)} className="text-xs text-accent hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">Show in conversation</button>
              </li>
            ))}
          </ul>
        )}
      </Card>
      {r.intent.n > 0 && (
        <Card className="space-y-3">
          <h3 className="text-sm font-semibold">Intent readings</h3>
          <p className="text-sm text-muted">Samvaad read <span className="tabular font-medium text-text">{r.intent.n}</span> customer lines and matched what the controller took them for on <span className="tabular font-medium text-text">{r.intent.agree}</span> ({pct(r.intent.pct)}).</p>
          {r.intent.differ.length > 0 && (
            <ul className="divide-y divide-border rounded-input border border-border" aria-label="Different intent readings">
              {r.intent.differ.map((d) => (
                <li key={d.index} className="flex flex-wrap items-center gap-x-3 px-3 py-2 text-sm"><span className="min-w-0 flex-1 text-muted">“{clip(text(d.index))}”<br /><span className="text-text">Controller: {d.parser.replace(/_/g, " ")} · Samvaad: {d.samvad.replace(/_/g, " ")}</span></span>
                  <button type="button" onClick={() => onOpenTurn(d.index)} className="text-xs text-accent hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">Show in conversation</button></li>
              ))}
            </ul>
          )}
        </Card>
      )}
    </div>
  );
}
