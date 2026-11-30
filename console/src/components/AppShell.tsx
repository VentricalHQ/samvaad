import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { Menu, X } from "lucide-react";
import { cn } from "@/lib/cn";
import { useReviewCount } from "@/features/review/ReviewCount";
import { SamvaadLockup, SamvaadMark } from "./SamvaadMark";
import { ErrorBoundary } from "./ErrorBoundary";
import { ThemeToggle } from "./ThemeToggle";
import { LiveStatus } from "./shell/LiveStatus";
import { NAV_GROUPS, whereIs, type NavGroup } from "./shell/nav";

const Count = ({ n }: { n: number }) => <span className="tabular ml-auto rounded-pill bg-sun-soft px-1.5 py-px text-xs font-medium text-sun-ink" title={`${n} waiting for review`}>{n}</span>;

// The sidebar's grouped links: a small caps label per group, then its pages with a line icon.
function SideLinks({ groups, review }: { groups: NavGroup[]; review: number }) {
  return (
    <div className="space-y-5">
      {groups.map((g) => (
        <div key={g.id}>
          <p className="px-3 pb-1.5 text-[11px] font-semibold uppercase tracking-[0.08em] text-subtle">{g.label}</p>
          <ul className="space-y-0.5">
            {g.items.map(({ to, label, icon: Icon, end }) => (
              <li key={to}>
                <NavLink to={to} end={end} className={({ isActive }) => cn("flex items-center gap-3 rounded-input px-3 py-2 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring", isActive ? "bg-accent-soft text-accent" : "text-muted hover:bg-surface-2 hover:text-text")}>
                  <Icon className="h-[18px] w-[18px] shrink-0" aria-hidden /><span>{label}</span>{to === "/review" && review > 0 && <Count n={review} />}
                </NavLink>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}

// App frame: a grouped sidebar plus a band across the top with where you are and the live state. On a phone the sidebar becomes a top bar with a menu.
export function AppShell() {
  const review = useReviewCount();
  const { pathname } = useLocation();
  const [menu, setMenu] = useState(false);
  const here = whereIs(pathname);
  useEffect(() => setMenu(false), [pathname]);

  const burger = (
    <button type="button" aria-label={menu ? "Close menu" : "Open menu"} aria-expanded={menu} onClick={() => setMenu(!menu)} className="inline-flex h-9 w-9 items-center justify-center rounded-input text-muted hover:bg-surface-2 hover:text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring lg:hidden">
      {menu ? <X className="h-5 w-5" aria-hidden /> : <Menu className="h-5 w-5" aria-hidden />}
    </button>
  );
  const phoneMenu = menu && (
    <nav aria-label="Pages" className="space-y-4 border-b border-border bg-surface px-3 py-4 lg:hidden">
      <SideLinks groups={NAV_GROUPS} review={review.count} />
      <div className="border-t border-border pt-3"><LiveStatus compact /></div>
    </nav>
  );
  const main = <main className="flex min-h-0 min-w-0 flex-1 flex-col overflow-y-auto overscroll-contain"><ErrorBoundary key={pathname}><Outlet /></ErrorBoundary></main>;

  return (
    <div className="flex h-dvh bg-bg text-text">
      <aside className="hidden w-[216px] shrink-0 flex-col border-r border-border bg-surface lg:flex" aria-label="Navigation">
        <div className="flex h-14 items-center px-5"><SamvaadLockup /></div>
        <div className="px-5 pb-2" title="The model family that runs the calls"><SamvaadLockup /></div>
        <nav className="min-h-0 flex-1 overflow-y-auto px-3 py-3" aria-label="Pages"><SideLinks groups={NAV_GROUPS} review={review.count} /></nav>
        <div className="flex items-center justify-between border-t border-border px-4 py-3"><span className="text-xs text-subtle">Voice agent console</span><ThemeToggle /></div>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="z-30 shrink-0 border-b border-border bg-bg/95 backdrop-blur">
          <div className="flex min-h-14 flex-wrap items-center gap-x-4 gap-y-1.5 px-4 py-2 md:px-6">
            <SamvaadMark className="lg:hidden" />
            {here && <p className="hidden items-baseline gap-2 lg:flex"><span className="text-[11px] font-semibold uppercase tracking-[0.08em] text-subtle">{here.group.label}</span><span className="text-subtle" aria-hidden>/</span><span className="text-md font-semibold">{here.item.label}</span></p>}
            <div className="ml-auto hidden lg:block"><LiveStatus /></div>
            <div className="ml-auto flex items-center gap-1 lg:hidden"><LiveStatus compact />{burger}</div>
          </div>
          {phoneMenu}
        </header>
        {main}
      </div>
    </div>
  );
}
