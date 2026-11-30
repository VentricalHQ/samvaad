import { useState } from "react";
import { ChevronDown, FlaskConical, Sparkles } from "lucide-react";
import { Popover } from "@/components/Popover";
import { Button } from "@/design-system";

// The two costly tools, tucked into a header menu: both show an estimate before anything is spent.
export function ActionsMenu({ onGenerate, onRunTest, disabled }: { onGenerate: () => void; onRunTest: () => void; disabled?: boolean }) {
  const [open, setOpen] = useState(false);
  const item = "flex w-full items-start gap-2.5 rounded-input px-2.5 py-2 text-left text-sm text-text hover:bg-surface-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";
  return (
    <span className="relative">
      <Button variant="secondary" data-popover-trigger aria-haspopup="menu" aria-expanded={open} disabled={disabled} onClick={() => setOpen((o) => !o)}>
        Actions<ChevronDown className="h-4 w-4" aria-hidden />
      </Button>
      <Popover open={open} onClose={() => setOpen(false)} align="right" label="Actions" className="top-full w-72 p-1.5">
        <div role="menu">
          <button role="menuitem" type="button" className={item} onClick={() => { setOpen(false); onGenerate(); }}>
            <Sparkles className="mt-0.5 h-4 w-4 shrink-0 text-accent" aria-hidden />
            <span><span className="block font-medium">Generate suggestions</span><span className="block text-xs text-muted">Have the AI draft entries. You see the cost first.</span></span>
          </button>
          <button role="menuitem" type="button" className={item} onClick={() => { setOpen(false); onRunTest(); }}>
            <FlaskConical className="mt-0.5 h-4 w-4 shrink-0 text-accent" aria-hidden />
            <span><span className="block font-medium">Run test</span><span className="block text-xs text-muted">Check how well the bot tells these apart.</span></span>
          </button>
        </div>
      </Popover>
    </span>
  );
}
