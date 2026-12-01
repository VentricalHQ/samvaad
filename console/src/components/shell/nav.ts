import { Bot, Boxes, Database, FileText, FlaskConical, History, Inbox, Phone, Settings as SettingsIcon, Tag, Volume2, type LucideIcon } from "lucide-react";

export type NavItem = { to: string; label: string; hint: string; icon: LucideIcon; end?: boolean };
export type NavGroup = { id: string; label: string; items: NavItem[] };

// Three groups by what you are doing: run calls, improve what the bot learned, build what it says and knows.
export const NAV_GROUPS: NavGroup[] = [
  { id: "operate", label: "Operate", items: [
    { to: "/", label: "Call", hint: "Place a call and watch it live", icon: Phone, end: true },
    { to: "/history", label: "History", hint: "Past calls and what they taught", icon: History },
  ] },
  { id: "improve", label: "Improve", items: [
    { to: "/review", label: "Review", hint: "Teach the bot from real calls", icon: Inbox },
    { to: "/gold", label: "Gold set", hint: "Label the lines models are scored on", icon: Tag },
    { to: "/voice-test", label: "Voice test", hint: "Rate how human each voice sounds", icon: Volume2 },
  ] },
  { id: "labs", label: "Labs", items: [
    { to: "/labs", label: "Labs", hint: "Try each model alone or side by side", icon: FlaskConical },
  ] },
  { id: "build", label: "Build", items: [
    { to: "/script", label: "Script", hint: "What Pari says, by version", icon: FileText },
    { to: "/bots", label: "Bots", hint: "Each bot's voice, tone and versions", icon: Bot },
    { to: "/models", label: "Models", hint: "Samvaad releases and how they score", icon: Boxes },
    { to: "/dataset", label: "Dataset", hint: "The calls the models learn from", icon: Database },
  ] },
  { id: "configure", label: "Configure", items: [
    { to: "/settings", label: "Settings", hint: "Who listens, writes and speaks, and the defaults", icon: SettingsIcon },
  ] },
];

// The group and item for a path ("/history/abc" is History), for the breadcrumb and the highlighted menu.
export function whereIs(pathname: string): { group: NavGroup; item: NavItem } | null {
  for (const group of NAV_GROUPS) for (const item of group.items) {
    if (item.end ? pathname === item.to : pathname === item.to || pathname.startsWith(`${item.to}/`)) return { group, item };
  }
  return null;
}
