import { Navigate, useSearchParams } from "react-router-dom";

// The Objections page is gone: what the bot RECOGNISES is the "Recognition examples" tab in Review, and what it SAYS (objection
// replies, Q&A answers) is in the Script page. Old links land in the right place.
export function ObjectionsRedirect() {
  const [p] = useSearchParams();
  if (p.get("view") === "inbox") return <Navigate to="/review" replace />;
  const kind = p.get("tab"); // the old kind tab: example, negative, rebuttal, reassure
  if (kind === "rebuttal" || kind === "reassure") return <Navigate to="/script" replace />;
  const q = new URLSearchParams({ tab: "examples" });
  const type = p.get("type");
  if (type) q.set("type", type);
  if (kind === "negative") q.set("kind", "negative");
  return <Navigate to={`/review?${q}`} replace />;
}
