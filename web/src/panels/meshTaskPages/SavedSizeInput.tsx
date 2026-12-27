/** One object's own size or height, saved when the field is left: empty follows the mesh settings. */
import { useEffect, useRef, useState } from "react";

export function savedSizeText(raw: unknown, display: string | undefined): string {
  if (display !== undefined && display !== "") return display;
  if (typeof raw === "object" && raw !== null && "value" in raw) {
    const value = (raw as { value: unknown }).value;
    const expression = (raw as { expr?: unknown }).expr;
    const unit = (raw as { unit?: unknown }).unit;
    if (typeof expression === "string" && expression !== "") return expression;
    if (typeof value === "number") return typeof unit === "string" && unit !== "" ? `${value} [${unit}]` : String(value);
  }
  if (typeof raw === "number" || typeof raw === "string") return String(raw);
  return "";
}

/** A per-object override follows saved model values and keeps a refused edit beside its row. */
export function SavedSizeInput({
  value,
  placeholder,
  label,
  disabled,
  onCommit,
}: {
  value: string;
  placeholder: string;
  label: string;
  disabled: boolean;
  onCommit(value: string | null): Promise<unknown>;
}) {
  const [draft, setDraft] = useState(value);
  const [error, setError] = useState("");
  const inFlight = useRef(false);
  const lastSubmitted = useRef<string | null>(null);
  useEffect(() => {
    setDraft(value);
    setError("");
    lastSubmitted.current = null;
  }, [value]);
  const save = () => {
    if (disabled || inFlight.current) return;
    const next = draft.trim();
    if (next === value || next === lastSubmitted.current) return;
    inFlight.current = true;
    lastSubmitted.current = next;
    void onCommit(next === "" ? null : next)
      .then(() => setError(""), (err: unknown) => {
        lastSubmitted.current = null;
        setError(err instanceof Error ? err.message : String(err));
      })
      .finally(() => { inFlight.current = false; });
  };
  return (
    <>
      <input
        className={`task-input${error ? " error" : ""}`}
        placeholder={placeholder}
        aria-label={label}
        aria-invalid={error !== ""}
        disabled={disabled}
        value={draft}
        onChange={(event) => {
          setDraft(event.target.value);
          setError("");
          lastSubmitted.current = null;
        }}
        onBlur={save}
        onKeyDown={(event) => {
          if (event.key === "Enter") {
            event.preventDefault();
            save();
          } else if (event.key === "Escape") {
            event.preventDefault();
            setDraft(value);
            setError("");
            lastSubmitted.current = null;
          }
        }}
      />
      {error !== "" && <div role="alert" className="task-warning-text">{error}</div>}
    </>
  );
}
