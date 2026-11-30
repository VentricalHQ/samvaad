import type { ObjEntry } from "@/lib/objections";

// Which library replies a script major version actually uses (Track A's rule):
//  - a reply tagged for a script is used by that script only;
//  - an untagged seed reply is a fallback: used only when that script has no tagged reply of the same type and kind;
//  - a reply written in the console (untagged, not a seed) applies to every version.
export type Use = { applies: boolean; label: string; muted: boolean };

const tagOf = (e: ObjEntry) => (e.script == null || String(e.script) === "" ? null : String(e.script));
const keyOf = (e: Pick<ObjEntry, "type" | "kind">) => `${e.type}|${e.kind}`;

export function replyUse(items: ObjEntry[], major: number | null): (e: ObjEntry) => Use {
  const mine = major == null ? null : String(major);
  const overridden = new Set(items.filter((e) => mine !== null && tagOf(e) === mine).map(keyOf));
  return (e) => {
    const tag = tagOf(e);
    if (major == null) return { applies: true, label: tag ? `script ${tag}` : e.source === "seed" ? "fallback (untagged)" : "every version", muted: false };
    if (tag) return tag === mine ? { applies: true, label: `script ${tag}`, muted: false } : { applies: false, label: `script ${tag} only`, muted: true };
    if (e.source === "seed") return overridden.has(keyOf(e)) ? { applies: false, label: "fallback (untagged), overridden", muted: true } : { applies: true, label: "fallback (untagged)", muted: false };
    return { applies: true, label: "every version", muted: false };
  };
}
