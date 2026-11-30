import * as Dialog from "@radix-ui/react-dialog";
import { X } from "lucide-react";
import type { ReactNode } from "react";
import { cn } from "../../lib/cn";

// Drawer / SidePanel (UI-TRD §4.3, §4.5): the master pattern for create/edit/detail — slides
// in from the right, low-opacity scrim, focus-trapped (Radix Dialog), Esc closes. Sticky
// header (title + close + optional primary action), scrollable body, optional sticky footer.
// Never a centered modal (that is reserved for ConfirmDialog only).
export function Drawer({
  open,
  title,
  description,
  onClose,
  width = "md",
  headerAction,
  footer,
  children,
}: {
  open: boolean;
  title: string;
  description?: string;
  onClose: () => void;
  width?: "md" | "lg";
  headerAction?: ReactNode;
  footer?: ReactNode;
  children: ReactNode;
}) {
  return (
    <Dialog.Root open={open} onOpenChange={(o) => !o && onClose()}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/40 data-[state=open]:animate-[overlay-in_150ms_ease-out] data-[state=closed]:animate-[overlay-out_150ms_ease-in]" />
        <Dialog.Content
          className={cn(
            "fixed inset-y-0 right-0 z-50 flex w-full flex-col bg-surface shadow-e-lg outline-none",
            "border-l border-border",
            "data-[state=open]:animate-[drawer-in_200ms_ease-out] data-[state=closed]:animate-[drawer-out_200ms_ease-in]",
            width === "lg" ? "max-w-[669px]" : "max-w-[493px]",
          )}
        >
          <header className="sticky top-0 flex items-center justify-between gap-3 border-b border-border bg-surface px-5 py-4">
            <div className="min-w-0">
              <Dialog.Title className="truncate text-md font-semibold text-text">{title}</Dialog.Title>
              {description ? (
                <Dialog.Description className="truncate text-xs text-muted">{description}</Dialog.Description>
              ) : (
                <Dialog.Description className="sr-only">{title}</Dialog.Description>
              )}
            </div>
            <div className="flex shrink-0 items-center gap-2">
              {headerAction}
              <Dialog.Close
                className="rounded-md p-1.5 text-subtle transition-colors hover:bg-surface-2 hover:text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                aria-label="Close panel"
              >
                <X className="h-4 w-4" />
              </Dialog.Close>
            </div>
          </header>
          <div className="flex-1 overflow-y-auto px-5 py-4">{children}</div>
          {footer ? (
            <footer className="sticky bottom-0 flex items-center justify-end gap-2 border-t border-border bg-surface px-5 py-3">
              {footer}
            </footer>
          ) : null}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
