// Readable names for script line ids ("ask_meter" -> "Meter question"). Unknown ids are spelled out from their parts.
const NAMES: Record<string, string> = {
  intro: "Introduction", pitch_visit: "Visit pitch", ask_roof_combo: "Roof and combo question", ask_timeline_finance: "Timeline and finance question",
  close_offer: "Closing offer", greet_identity: "Greeting",
};
const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

export function lineName(id: string | null | undefined): string {
  if (!id) return "–";
  if (NAMES[id]) return NAMES[id];
  const [head, ...rest] = id.split("_");
  const tail = rest.join(" ");
  if (head === "ask" && tail) return `${cap(tail)} question`;
  if (head === "ack" && tail) return `Acknowledge ${tail}`;
  if (head === "greet" && tail) return `Greeting: ${tail}`;
  return cap(id.replace(/_/g, " "));
}
