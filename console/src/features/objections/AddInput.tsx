import { useState, type FormEvent } from "react";
import { Plus } from "lucide-react";
import { Button } from "@/design-system";

// Add an entry. A 422 from the server (the claim check, a duplicate, empty text) shows as the reason
// right under the input, so the operator can fix the wording.
export function AddInput({ placeholder, onAdd, hint }: { placeholder: string; onAdd: (text: string) => Promise<unknown>; hint?: string }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!text.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await onAdd(text.trim());
      setText("");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={submit} className="border-t border-border px-4 py-3">
      <div className="flex gap-2">
        <input
          value={text}
          onChange={(e) => { setText(e.target.value); if (error) setError(null); }}
          placeholder={placeholder}
          aria-label={placeholder}
          aria-invalid={error ? true : undefined}
          className={`h-9 min-w-0 flex-1 rounded-input border bg-surface px-3 text-sm text-text placeholder:text-subtle focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60 ${error ? "border-danger-fg" : "border-border"}`}
        />
        <Button type="submit" size="md" loading={busy} disabled={!text.trim()}>
          <Plus className="h-4 w-4" />Add
        </Button>
      </div>
      {hint && !error && <p className="mt-1.5 text-xs text-muted">{hint}</p>}
      {error && <p role="alert" className="mt-1.5 text-xs text-danger-fg">{error}</p>}
    </form>
  );
}
