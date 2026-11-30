import type { ReactNode } from "react";

// The header every page starts with: title and a one-line description on the left, the primary actions on the right.
// A tab or filter bar goes below it, as `children`.
export function PageHeader({ title, description, actions, children }: { title: string; description?: string; actions?: ReactNode; children?: ReactNode }) {
  return (
    <header className="shrink-0 pb-3">
      <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-2">
        <div className="min-w-0">
          <h2 className="text-lg font-semibold leading-tight">{title}</h2>
          {description && <p className="mt-0.5 hidden text-sm text-muted sm:block">{description}</p>}
        </div>
        {actions && <div className="flex flex-wrap items-center gap-x-4 gap-y-1">{actions}</div>}
      </div>
      {children && <div className="mt-3">{children}</div>}
    </header>
  );
}
