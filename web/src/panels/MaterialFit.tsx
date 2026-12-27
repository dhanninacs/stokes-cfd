/**
 * Measured points to a property: a table to paste into, the forms the server fitted to it with the error each
 * makes on points it was not shown, and the curve through the points before anything is changed. Nothing is
 * applied until Apply sends one `material.fit_data`.
 */
import { useEffect, useMemo, useRef, useState } from "react";
import type { NodeSummary } from "../api/types";
import { Note } from "../components/Note";
import { Button, Segmented } from "../components/ui";
import { useStore } from "../state/store";
import { callMaterial, refusal } from "./materialApi";
import { PROPERTY_LABELS, numberText } from "./materialEditorModel";
import { extraUnits, fitSweeps, formName, isStoredPoints, percent, pointsCall, previewOf, ranked, sheetUnit, type Compared, type FitSweep } from "./materialFitModel";
import MaterialPlot from "./MaterialPlot";
import MaterialTable from "./MaterialTable";

const SWEEPS: Readonly<Record<FitSweep, string>> = { temperature: "Temperature", strain_rate: "Shear rate" };
/** Typing settles before the server is asked. */
const SETTLE_MS = 350;

export default function MaterialFit({ material, node, onClose }: { material: NodeSummary; node: NodeSummary; onClose(): void }) {
  const units = useStore((s) => s.units);
  const property = node.name;
  const label = PROPERTY_LABELS[property] ?? property;
  const stored = isStoredPoints(node.meta?.data) ? node.meta.data : null;
  const own = units?.dimensions[String(node.params.dimension)];
  const [sweep, setSweep] = useState<FitSweep>(stored?.sweep ?? "temperature");
  const [rows, setRows] = useState<[string, string][]>(() => stored?.x.map((x, i): [string, string] => [numberText(x), numberText(stored.values[i])]) ?? []);
  const [typed, setTyped] = useState<[string, string]>(() => (stored !== null ? [stored.sweep === "temperature" ? "K" : "1/s", own?.si_unit ?? ""] : ["degC", sheetUnit(property, own?.display.si ?? own?.si_unit ?? "")]));
  const [source, setSource] = useState(stored?.source ?? "");
  const [found, setFound] = useState<Compared | null>(null);
  const [picked, setPicked] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const asked = useRef(0);

  const across = sweep === "strain_rate" ? ["1/s"] : ["degC", "K", "degF"];
  const along = own === undefined ? [""] : [...new Set([own.si_unit, ...Object.values(own.display), ...extraUnits(property, sweep)])];
  const call = useMemo(() => pointsCall(property, sweep, rows, typed), [property, sweep, rows, typed]);

  useEffect(() => {
    const turn = ++asked.current;
    if ("error" in call) {
      setFound(null);
      setError(call.error);
      return;
    }
    const timer = window.setTimeout(() => {
      callMaterial("material.compare_fits", { material: material.id, ...call.params })
        .then((reply) => {
          if (turn !== asked.current) return;
          setFound(reply as Compared);
          setError("");
        })
        .catch((err: unknown) => {
          if (turn !== asked.current) return;
          setFound(null);
          setError(refusal(err));
        });
    }, SETTLE_MS);
    return () => window.clearTimeout(timer);
  }, [call, material.id]);

  const forms = useMemo(() => ranked(found?.fits ?? []), [found]);
  const keyOf = (f: { method: string; degree: number }) => `${f.method}:${f.degree}`;
  const form = forms.find((f) => keyOf(f) === picked) ?? forms[0];

  const apply = async () => {
    if ("error" in call || form === undefined || busy) return;
    setBusy(true);
    try {
      const exact = form.method.endsWith("polynomial") && !form.method.startsWith("rational");
      const asks = form.chosen ? {} : { method: form.method, ...(exact ? { degree: form.degree } : {}) };
      await callMaterial("material.fit_data", { material: material.id, ...call.params, ...asks, source });
      onClose();
    } catch (err) {
      setError(refusal(err));
    } finally {
      setBusy(false);
    }
  };
  const turnTo = (next: FitSweep) => {
    setSweep(next);
    setTyped([next === "strain_rate" ? "1/s" : "degC", sheetUnit(property, own?.display.si ?? own?.si_unit ?? "")]);
    setPicked(null);
  };
  return (
    <div className="space-y-2" data-ws="material-fit" data-property={property}>
      {fitSweeps(property).length > 1 && <Segmented label="Measured against" value={sweep} onChange={turnTo} options={fitSweeps(property).map((s) => ({ value: s, label: SWEEPS[s] }))} />}
      <MaterialTable
        rows={rows}
        units={typed}
        choices={[across, along]}
        axisLabel={SWEEPS[sweep]}
        valueLabel={label}
        tip="Copy two columns in a spreadsheet and paste them into any cell. Any order; repeat measurements are fine."
        disabled={busy}
        onRows={setRows}
        onUnits={setTyped}
      />
      {error !== "" && (
        <div role="alert" className="text-[12px]" style={{ color: "var(--danger)" }}>
          {error}
        </div>
      )}
      {found !== null && form !== undefined && (
        <>
          <MaterialPlot data={previewOf(found, form)} property={property} label={label} />
          <div className="max-h-[190px] overflow-y-auto" role="radiogroup" aria-label="Form">
            <div className="muted flex justify-between px-2 pb-1 text-[11.5px]">
              <span>Form</span>
              <span title="The error on points left out of the fit, typical (rms). A form that only follows the scatter does badly here.">Error on unseen points</span>
            </div>
            {forms.map((f) => (
              <button
                key={keyOf(f)}
                type="button"
                role="radio"
                aria-checked={f === form}
                className={`fit-row no-drag ${f === form ? "active" : ""}`}
                title={f.note !== "" ? "Runs through every point, scatter included" : `On the points themselves: ${percent(f.rms_rel_err)} typical, ${percent(f.max_rel_err)} at worst`}
                onClick={() => setPicked(keyOf(f))}
              >
                <span className="truncate">{formName(f)}</span>
                {f.chosen && <span className="muted text-[11px]">best</span>}
                <span className="mono ml-auto shrink-0">{f.cross_rel_err === null ? "–" : percent(f.cross_rel_err)}</span>
              </button>
            ))}
          </div>
          {found.advice !== null && form.chosen && <Note tip={found.advice}>No form follows these points closely</Note>}
        </>
      )}
      <label className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[12.5px]" title="Kept with the points, so the next person knows">
        <span className="grow basis-[90px]">Source</span>
        <input className="field grow basis-[190px]" autoComplete="off" maxLength={500} placeholder="Data sheet, report, measurement" value={source} onChange={(e) => setSource(e.target.value)} />
      </label>
      <div className="flex flex-wrap gap-1.5">
        <Button variant="primary" onClick={() => void apply()} disabled={busy || form === undefined} data-ws="material-fit-apply">
          Use this fit
        </Button>
        <Button onClick={onClose} disabled={busy}>
          Cancel
        </Button>
      </div>
    </div>
  );
}
