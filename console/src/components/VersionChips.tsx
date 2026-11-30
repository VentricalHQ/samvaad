import { StatusPill } from "@/design-system";
import { familyName } from "@/lib/family";
import { scriptFamilyName } from "@/lib/versions";

// "Script 1.0.0" and "Model 2.0.0": which wording and which shadow model a call runs with, or ran with.
// `dashes` shows "—" for a missing one (a past call from before versions were recorded); otherwise a missing one is left out.
export function VersionChips({ script, family, hash, model, chooser, writer, listener, bundle, bundleTip, dashes, title }: { script: string | null; family?: string | null; hash?: string | null; model: string | null; chooser?: string | null; writer?: string | null; listener?: string | null; bundle?: string | null; bundleTip?: string; dashes?: boolean; title?: string }) {
  const chip = (label: string, v: string | null, tip: string) =>
    v || dashes ? <StatusPill tone="neutral" className="normal-case" key={label}><span title={tip}>{label} <span className="tabular">{v ?? "—"}</span></span></StatusPill> : null;
  const a = chip(scriptFamilyName(family) ?? "Script", script, `${title ?? "The script version"}${hash ? ` · hash ${hash}` : ""}`);
  const b = chip(familyName("intent"), model, `${title ?? "The shadow model"}: it reads the customer's words and records a prediction, but never changes what the bot says`);
  const d = bundle ? chip("Samvaad", bundle, bundleTip ?? "The Samvaad bundle (intent model + reply chooser)") : null;
  const c = chooser ? chip(familyName("reply-chooser"), chooser, "The reply chooser: picks which line the bot says next") : null;
  const w = writer ? chip(familyName("reply-writer"), writer, "The Samvaad Likho that wrote this call's replies") : null;
  const l = listener ? chip(familyName("suno"), listener, "The Samvaad Suno that turned the customer's speech into text") : null;
  if (!a && !b && !c && !d && !w && !l) return null;
  return <span className="inline-flex flex-wrap items-center gap-1.5">{a}{d ?? <>{b}{c}</>}{w}{l}</span>;
}
