import type { CSSProperties, ReactNode } from "react";
import { cn } from "@/lib/cn";

// A list on the left and the selected item on the right, like an email client. The full width (max 1600px) is used.
// Desktop: locked to the window, each pane scrolls on its own. Phone: one pane at a time, the list first, then the item
// (the item carries its own Back). `header` is the PageHeader above both panes.
export function MasterDetail({ header, list, detail, selected, empty, listWidth = 340 }: { header: ReactNode; list: ReactNode; detail: ReactNode; selected: boolean; empty?: ReactNode; listWidth?: number }) {
  return (
    <div className="mx-auto flex w-full max-w-[1600px] flex-1 flex-col px-4 py-4 md:px-6 lg:min-h-0">
      {header}
      <div
        className="grid min-h-0 gap-6 lg:gap-8 lg:flex-1 lg:grid-rows-[minmax(0,1fr)] lg:[grid-template-columns:var(--list-w)_minmax(0,1fr)]"
        style={{ "--list-w": `${listWidth}px` } as CSSProperties}
      >
        <div className={cn("min-h-0 lg:h-full lg:overflow-y-auto lg:overscroll-contain", selected && "hidden lg:block")}>{list}</div>
        <section className={cn("min-w-0 lg:h-full lg:min-h-0 lg:overflow-y-auto lg:overscroll-contain", !selected && "hidden lg:block")} aria-label="Details">
          {selected ? detail : empty}
        </section>
      </div>
    </div>
  );
}
