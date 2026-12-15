/**
 * The Run card's relaxation, folded away until it is wanted: the under-relaxation factors this set-up reads
 * (`solve.relaxation`), each an empty box showing the engine's own value. Full mode has the same settings under
 * Advanced. A factor goes through `solve.configure`; an emptied box gives the engine's value back. Nothing is drawn
 * for a transient run, which relaxes nothing.
 */
import { useEffect, useState } from "react";
import { configureSolve } from "../../panels/runControl";
import { useStore } from "../../state/store";
import type { NodeSummary } from "../../api/types";
import { messageOf } from "../commands";
import { ErrorLine, Note } from "../controls";
import ResultsSection from "../ResultsSection";
import { factorInput, readFactors, relaxationSummary, type Factor } from "./relaxationModel";

function FactorBox({ factor, disabled, onFail }: { factor: Factor; disabled: boolean; onFail: (message: string) => void }) {
  const [draft, setDraft] = useState<string | null>(null);
  const commit = () => {
    const typed = draft;
    setDraft(null);
    if (typed === null) return;
    const read = factorInput(typed);
    if ("error" in read) {
      onFail(`${factor.label} ${read.error}`);
      return;
    }
    if (read.value === factor.value) return;
    onFail("");
    configureSolve({ values: { [factor.name]: read.value } }).catch((err: unknown) => onFail(messageOf(err)));
  };
  return (
    <label className="guided-field">
      <span>{factor.label}</span>
      <input
        className="field"
        inputMode="decimal"
        spellCheck={false}
        autoComplete="off"
        aria-label={`${factor.label} relaxation`}
        title="How much of each iteration's change is kept, above 0 and up to 1. Smaller is steadier and slower; empty is the solver's own."
        disabled={disabled}
        value={draft ?? (factor.value === null ? "" : String(factor.value))}
        placeholder={factor.placeholder}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === "Enter") e.currentTarget.blur();
          if (e.key === "Escape") setDraft(null);
        }}
        data-ws={`guided-${factor.name}`}
      />
    </label>
  );
}

export default function RelaxationOptions({ settings, disabled }: { settings: NodeSummary | null; disabled: boolean }) {
  const execute = useStore((s) => s.execute);
  const connected = useStore((s) => s.connected);
  const [open, setOpen] = useState(false);
  const [factors, setFactors] = useState<Factor[] | null>(null);
  const [error, setError] = useState("");

  // Asked again when the settings change: the engine, the model and the energy switch decide which factors are read.
  useEffect(() => {
    if (!connected || settings === null) return;
    let live = true;
    execute("solve.relaxation", {}, { silent: true })
      .then((raw) => live && setFactors(readFactors(raw)))
      .catch(() => live && setFactors(null));
    return () => {
      live = false;
    };
  }, [settings, connected, execute]);

  if (settings === null || factors === null || factors.length === 0) return null;
  return (
    <ResultsSection title="Relaxation" open={open} onToggle={() => setOpen((o) => !o)} summary={relaxationSummary(factors)} ws="guided-relaxation">
      {factors.map((f) => (
        <FactorBox key={f.name} factor={f} disabled={disabled} onFail={setError} />
      ))}
      <Note tip="Under-relaxation keeps part of the last iteration's answer. Lower the factors when a run diverges; raise them when it converges slowly.">Lower steadies a run, higher speeds it</Note>
      <ErrorLine text={error} />
    </ResultsSection>
  );
}
