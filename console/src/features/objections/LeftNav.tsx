import { useEffect, useState } from "react";
import { ChevronRight, Inbox } from "lucide-react";
import { Link } from "react-router-dom";
import { cn } from "@/lib/cn";
import { typeLabel, type TypeSummary } from "./model";

export type NavTarget = { view: "type"; type: string };

function NavButton({ on, onClick, children }: { on: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      aria-current={on ? "true" : undefined}
      onClick={onClick}
      className={cn(
        "flex shrink-0 items-center justify-between gap-3 rounded-input border px-3 py-2 text-left text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring lg:w-full",
        on ? "border-accent bg-accent-soft font-medium text-accent" : "border-border bg-surface text-text hover:bg-surface-2 lg:border-transparent lg:bg-transparent",
      )}
    >
      {children}
    </button>
  );
}

function Counts({ r }: { r: TypeSummary }) {
  return (
    <span className="flex items-center gap-1.5">
      {r.suggested > 0 && (
        <span className="rounded-pill bg-warning-bg px-1.5 py-px text-[11px] font-medium text-warning-fg" title={`${r.suggested} suggested, waiting for approval`}>
          {r.suggested} suggested
        </span>
      )}
      <span className="tabular text-xs text-subtle" title={`${r.total} entries`}>{r.total}</span>
    </span>
  );
}

function Group({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <>
      <p className="hidden px-3 pb-1 pt-3 text-[11px] font-medium uppercase tracking-wide text-subtle lg:block">{title}</p>
      {children}
    </>
  );
}

// Left navigation: the Review inbox first (a count of everything waiting for a decision), then the
// objection types, then the Q&A bank. Desktop: a column that stays in view. Phone: a pinned chip strip.
export function LeftNav({
  target, onNavigate, inboxCount, objections, intents, questions, hideInbox,
}: {
  target: NavTarget;
  onNavigate: (t: NavTarget) => void;
  inboxCount: number;
  objections: TypeSummary[];
  intents: TypeSummary[];
  questions: TypeSummary[];
  hideInbox?: boolean; // inside Review the link back to Review is pointless
}) {
  const inQuestions = questions.some((q) => q.type === target.type);
  const [qOpen, setQOpen] = useState(inQuestions);
  useEffect(() => { if (inQuestions) setQOpen(true); }, [inQuestions]); // e.g. jumped here from search
  const qWaiting = questions.reduce((a, r) => a + r.suggested, 0);

  return (
    <nav
      aria-label="Recognition examples by type"
      className="-mx-4 flex gap-2 overflow-x-auto px-4 py-2 max-lg:sticky max-lg:top-0 max-lg:z-10 max-lg:bg-bg lg:sticky lg:top-6 lg:mx-0 lg:max-h-[calc(100dvh-8rem)] lg:flex-col lg:gap-1 lg:self-start lg:overflow-y-auto lg:px-0 lg:py-0"
    >
      {/* Reviewing suggestions lives on its own tab; this is the way there. */}
      {!hideInbox && <Link
        to="/review"
        className="flex shrink-0 items-center justify-between gap-3 rounded-input border border-border bg-surface px-3 py-2 text-left text-sm text-text transition-colors hover:bg-surface-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring lg:w-full lg:border-transparent lg:bg-transparent"
      >
        <span className="flex items-center gap-2 whitespace-nowrap"><Inbox className="h-4 w-4" aria-hidden />Review suggestions</span>
        <span className={cn("tabular rounded-pill px-1.5 py-px text-xs font-medium", inboxCount > 0 ? "bg-warning-bg text-warning-fg" : "text-subtle")} title={`${inboxCount} waiting for review`}>{inboxCount}</span>
      </Link>}
      <Group title="Objections">
        {objections.map((r) => (
          <NavButton key={r.type} on={target.type === r.type} onClick={() => onNavigate({ view: "type", type: r.type })}>
            <span className="whitespace-nowrap">{typeLabel(r.type)}</span>
            <Counts r={r} />
          </NavButton>
        ))}
      </Group>
      {intents.length > 0 && (
        <Group title="Intents">
          {intents.map((r) => (
            <NavButton key={r.type} on={target.type === r.type} onClick={() => onNavigate({ view: "type", type: r.type })}>
              <span className="whitespace-nowrap">{typeLabel(r.type)}</span>
              <Counts r={r} />
            </NavButton>
          ))}
        </Group>
      )}
      {questions.length > 0 && (
        <>
          {/* ~50 Q&A topics would swamp the list, so they sit behind one toggle (open while one is selected). */}
          <button
            type="button"
            aria-expanded={qOpen}
            onClick={() => setQOpen((o) => !o)}
            className="mt-1 flex shrink-0 items-center justify-between gap-3 rounded-input border border-border bg-surface px-3 py-2 text-left text-sm text-text hover:bg-surface-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring lg:w-full lg:border-transparent lg:bg-transparent"
          >
            <span className="flex items-center gap-2 whitespace-nowrap font-medium">
              <ChevronRight className={cn("h-4 w-4 text-subtle transition-transform", qOpen && "rotate-90")} aria-hidden />Questions
            </span>
            <span className="flex items-center gap-1.5">
              {qWaiting > 0 && <span className="rounded-pill bg-warning-bg px-1.5 py-px text-[11px] font-medium text-warning-fg">{qWaiting} suggested</span>}
              <span className="tabular text-xs text-subtle">{questions.length} topics</span>
            </span>
          </button>
          {qOpen && questions.map((r) => (
            <NavButton key={r.type} on={target.type === r.type} onClick={() => onNavigate({ view: "type", type: r.type })}>
              <span className="whitespace-nowrap lg:pl-5">{typeLabel(r.type)}</span>
              <Counts r={r} />
            </NavButton>
          ))}
        </>
      )}
    </nav>
  );
}
