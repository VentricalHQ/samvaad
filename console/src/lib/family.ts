// The model family is "Samvaad": "Samvaad Samjho 2.0.0" (intent), "Samvaad Chuno" (chooser), "Samvaad Likho" (writer), "Samvaad Suno" (listener). The server may send its own display_name;
// until it does, these names are used.
const NAMES: Record<string, string> = { intent: "Samvaad Samjho", "reply-chooser": "Samvaad Chuno", "reply-writer": "Samvaad Likho", suno: "Samvaad Suno", chooser: "Samvaad Chuno" };

export function familyName(family: string | null | undefined, displayName?: string | null): string {
  if (displayName) return displayName;
  const f = (family || "intent").trim();
  return NAMES[f] ?? `Samvaad ${f.split(/[-_\s]+/).filter(Boolean).map((w) => w[0].toUpperCase() + w.slice(1)).join(" ")}`;
}

export const modelLabel = (family: string | null | undefined, version: string, displayName?: string | null) => `${familyName(family, displayName)} ${version}`;
