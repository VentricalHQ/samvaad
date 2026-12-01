import { Sparkles } from "lucide-react";
import { StatusPill } from "@/design-system";
import { modeLabel } from "@/lib/format";
import type { ConvMode } from "@/lib/types";

// "Script", "Natural AI" or "Instruction-led": how the bot worded its lines on this call.
export function ModePill({ mode }: { mode: ConvMode | null | undefined }) {
  if (!mode) return null;
  return (
    <StatusPill tone="neutral" className={mode !== "script" ? "normal-case bg-accent-soft text-accent" : "normal-case"}>
      {mode !== "script" && <Sparkles className="h-3 w-3" aria-hidden />}
      {modeLabel(mode)}
    </StatusPill>
  );
}
