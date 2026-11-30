import { forwardRef, type InputHTMLAttributes, type ReactNode, type TextareaHTMLAttributes } from "react";
import { cn } from "../../lib/cn";

// Inputs (UI-TRD §4.3): outlined, --surface fill, accent focus ring, inline error (danger
// border + helper). Labels sit above via <Field>; help text muted.

const fieldClass =
  "w-full rounded-input border bg-surface px-3 text-text placeholder:text-subtle transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60 disabled:opacity-50";

export type InputProps = InputHTMLAttributes<HTMLInputElement> & { invalid?: boolean };

export const Input = forwardRef<HTMLInputElement, InputProps>(function Input(
  { className, invalid, ...props },
  ref,
) {
  return (
    <input
      ref={ref}
      className={cn(fieldClass, "h-9 text-sm", invalid ? "border-danger-fg" : "border-border", className)}
      {...props}
    />
  );
});

export type TextareaProps = TextareaHTMLAttributes<HTMLTextAreaElement> & { invalid?: boolean };

export const Textarea = forwardRef<HTMLTextAreaElement, TextareaProps>(function Textarea(
  { className, invalid, ...props },
  ref,
) {
  return (
    <textarea
      ref={ref}
      className={cn(fieldClass, "min-h-20 py-2 text-sm", invalid ? "border-danger-fg" : "border-border", className)}
      {...props}
    />
  );
});

// TextInput: convenience wrapper exposing the project's (value, onChange(v: string)) API on
// top of <Input>, so simple controlled call-sites stay terse.
export function TextInput({
  value,
  onChange,
  placeholder,
  invalid,
  type = "text",
  id,
}: {
  value: string;
  onChange: (v: string) => void;
  placeholder?: string;
  invalid?: boolean;
  type?: string;
  id?: string;
}) {
  return (
    <Input
      id={id}
      type={type}
      value={value}
      placeholder={placeholder}
      invalid={invalid}
      onChange={(e) => onChange(e.target.value)}
    />
  );
}

// Field: label-above wrapper with optional required marker, helper and error text.
export function Field({
  label,
  required,
  htmlFor,
  error,
  helper,
  children,
}: {
  label: string;
  required?: boolean;
  htmlFor?: string;
  error?: string;
  helper?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="space-y-1.5">
      <label htmlFor={htmlFor} className="block text-xs font-medium text-muted">
        {label}
        {required ? " *" : ""}
      </label>
      {children}
      {error ? (
        <p className="text-xs text-danger-fg">{error}</p>
      ) : helper ? (
        <p className="text-xs text-subtle">{helper}</p>
      ) : null}
    </div>
  );
}

export { fieldClass };
