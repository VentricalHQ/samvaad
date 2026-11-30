import { Link } from "react-router-dom";
import { TriangleAlert } from "lucide-react";
import { Card, StatusPill } from "@/design-system";
import { useCall } from "@/features/call/CallProvider";
import { LeadDetails, QualificationChecklist } from "@/features/call/LeadPanel";
import { typeLabel } from "@/features/objections/model";
import { formatCallback, humanize } from "@/lib/format";
import type { SavedCall } from "@/lib/types";
import { momentsFromTurns } from "./model";

function Section({ title, children, hint }: { title: string; children: React.ReactNode; hint?: string }) {
  return (
    <Card className="space-y-3">
      <div>
        <h3 className="text-xs font-medium uppercase tracking-wide text-subtle">{title}</h3>
        {hint && <p className="mt-0.5 text-xs text-muted">{hint}</p>}
      </div>
      {children}
    </Card>
  );
}

// What the call learned about the lead: the qualification gates, the details, anything to check at the visit, and
// the objections and questions the customer raised (each links to the line in the conversation).
export function LeadTab({ call }: { call: SavedCall }) {
  const { optionalStages } = useCall();
  const moments = momentsFromTurns(call.turns);
  const objections = moments.filter((m) => m.kind === "objection");
  const questions = moments.filter((m) => m.kind === "question");
  const callback = formatCallback(call.callback_label, call.callback_at);

  const list = (items: typeof moments, empty: string) =>
    items.length === 0 ? <p className="text-sm text-muted">{empty}</p> : (
      <ul className="divide-y divide-border">
        {items.map((m) => (
          <li key={m.turn_index} className="flex flex-wrap items-baseline gap-x-3 gap-y-1 py-2 text-sm">
            <StatusPill tone={m.kind === "objection" ? "warning" : "info"} className="normal-case">{m.kind === "objection" ? typeLabel(m.detected) : humanize(m.detected)}</StatusPill>
            <span className="min-w-0 flex-1 break-words text-text">{m.text}</span>
            <Link to={{ search: `?tab=conversation&turn=${m.turn_index}` }} className="text-xs font-medium text-accent underline-offset-2 hover:underline">Open in conversation</Link>
          </li>
        ))}
      </ul>
    );

  return (
    <div className="grid gap-4 xl:grid-cols-2">
      <div className="space-y-4">
        <Section title="Qualification">
          <QualificationChecklist fields={call.fields} flags={call.flags} stage={null} />
        </Section>
        {call.flags.length > 0 && (
          <Section title="To verify at the visit" hint="The call could not settle these, so the expert should check them.">
            <div className="flex flex-wrap gap-1.5">
              {call.flags.map((f) => (
                <StatusPill key={f} tone="warning" className="normal-case"><TriangleAlert className="h-3 w-3" />{humanize(f)}</StatusPill>
              ))}
            </div>
          </Section>
        )}
      </div>
      <div className="space-y-4">
        <Section title="Details">
          <LeadDetails fields={call.fields} flags={[]} callback={callback} optionalStages={optionalStages} headings={false} />
        </Section>
        <Section title="Objections raised" hint="Where the customer pushed back.">{list(objections, "None raised on this call.")}</Section>
        <Section title="Questions asked" hint="What the customer wanted to know.">{list(questions, "No questions asked.")}</Section>
      </div>
    </div>
  );
}
