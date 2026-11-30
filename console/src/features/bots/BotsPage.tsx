import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Card, ErrorState, Button, Skeleton } from "@/design-system";
import { LifecycleBadge } from "@/components/LifecycleBadge";
import { PageContainer } from "@/components/PageContainer";
import { PageHeader } from "@/components/PageHeader";
import { botsApi, voiceName, type Bot } from "@/lib/bots";

// Every bot persona, read-only: who it is, its voice, the version that is live and the scripts it uses. Open one to edit.
export function BotsPage() {
  const [bots, setBots] = useState<Bot[] | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const nav = useNavigate();
  const load = () => { setError(null); botsApi.list().then(setBots, (e: Error) => setError(e)); };
  useEffect(load, []);
  return (
    <PageContainer className="w-full space-y-6">
      <PageHeader title="Bots" description="Who can speak on a call: name, voice and tone. Saving makes a new version; the live one never changes." actions={<Button size="sm" onClick={() => nav("/bots/new")}>New bot</Button>} />
      {error ? <ErrorState error={error} onRetry={load} /> : !bots ? <Skeleton className="h-40 w-full" /> : bots.length === 0 ? <p className="text-sm text-muted">No bots yet.</p> : (
        <ul className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {bots.map((b) => (
            <li key={b.id}>
              <Link to={`/bots/${encodeURIComponent(b.id)}`} className="block rounded-card focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
                <Card className="space-y-2 transition-colors hover:bg-surface-2">
                  <h3 className="text-base font-semibold">{b.name}</h3>
                  <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-sm">
                    <dt className="text-muted">Gender</dt><dd>{b.gender || "—"}</dd>
                    <dt className="text-muted">Language</dt><dd>{b.language || "—"}</dd>
                    <dt className="text-muted">Voice</dt><dd>{voiceName(b.voice)}</dd>
                    <dt className="text-muted">Live version</dt><dd className="tabular">{b.live_version ?? "none yet"}{b.status ? <span className="ml-2"><LifecycleBadge status={b.status} /></span> : null}</dd>
                    <dt className="text-muted">Scripts</dt><dd>{b.scripts?.length ? b.scripts.map((s) => `${s.label ?? s.family} ${s.version}`).join(", ") : "—"}</dd>
                  </dl>
                </Card>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </PageContainer>
  );
}
