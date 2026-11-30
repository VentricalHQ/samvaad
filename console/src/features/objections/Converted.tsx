import type { ObjEntry } from "@/lib/objections";

export const CONVERT_HINT = "Write in any language; it will be converted to how Pari speaks.";

// The server saves the bot's Hindi/Devanagari version in `text`; `original_text` is what was typed, only when it differs.
// "Not converted: ..." in `reason` means the conversion failed and `text` is the original.
export function conversionOf(e: Pick<ObjEntry, "text" | "original_text" | "reason">) {
  const warning = e.reason?.startsWith("Not converted") ? e.reason : null;
  const original = e.original_text && e.original_text !== e.text ? e.original_text : null;
  return { warning, original };
}

export function WrittenAs({ entry }: { entry: Pick<ObjEntry, "text" | "original_text" | "reason"> }) {
  const { warning, original } = conversionOf(entry);
  if (!warning && !original) return null;
  return (
    <>
      {original && <p className="mt-1 break-words text-xs text-muted">Written as: {original}</p>}
      {warning && <p role="alert" className="mt-1 text-xs text-warning-fg">{warning}</p>}
    </>
  );
}
