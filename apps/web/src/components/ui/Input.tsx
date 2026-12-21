import { useId, type InputHTMLAttributes } from "react";

import { cn } from "../../lib/cn";

export interface InputProps extends Omit<InputHTMLAttributes<HTMLInputElement>, "id"> {
  label: string;
  hint?: string;
  error?: string;
  id?: string;
}

export function Input({ label, hint, error, id, className, ...rest }: InputProps) {
  const generatedId = useId();
  const inputId = id ?? generatedId;
  const hintId = hint !== undefined ? `${inputId}-hint` : undefined;
  const errorId = error !== undefined ? `${inputId}-error` : undefined;
  const describedBy = [hintId, errorId].filter(Boolean).join(" ") || undefined;

  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={inputId} className="text-[13px] font-medium text-ink">
        {label}
      </label>
      <input
        id={inputId}
        aria-invalid={error !== undefined ? true : undefined}
        aria-describedby={describedBy}
        className={cn(
          "vl-transition h-9 w-full rounded-md border bg-surface px-3 text-sm text-ink placeholder:text-muted/70",
          error !== undefined
            ? "border-blocked focus-visible:outline-blocked"
            : "border-hairline hover:border-hairline-strong",
          className,
        )}
        {...rest}
      />
      {hint !== undefined && error === undefined ? (
        <p id={hintId} className="text-xs text-muted">
          {hint}
        </p>
      ) : null}
      {error !== undefined ? (
        <p id={errorId} className="text-xs font-medium text-blocked">
          {error}
        </p>
      ) : null}
    </div>
  );
}
