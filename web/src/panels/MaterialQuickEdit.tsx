/**
 * "Edit properties" of the Guided Fluid card: density, viscosity, specific heat and conductivity as four
 * numbers in the project's units, at the material's reference temperature (which is what a run takes). A number
 * typed here makes that property a constant; More… opens the whole editor for anything finer.
 */
import { useEffect, useState } from "react";
import type { NodeSummary } from "../api/types";
import { Dialog } from "../components/Dialog";
import { Note } from "../components/Note";
import { Button } from "../components/ui";
import { prettyUnit } from "../util/units";
import { callMaterial, refusal } from "./materialApi";
import { PROPERTY_LABELS, type EvaluatedProperty } from "./materialEditorModel";
import MaterialEditor from "./MaterialEditor";

const SHOWN = ["density", "viscosity", "specific_heat", "thermal_conductivity"] as const;
const BARE = /^[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?$/;

interface Shown {
  text: string;
  unit: string;
  method: string;
}

export default function MaterialQuickEdit({ material, refTemperature }: { material: NodeSummary; refTemperature: number }) {
  const [held, setHeld] = useState<Readonly<Record<string, Shown>>>({});
  const [texts, setTexts] = useState<Readonly<Record<string, string>>>({});
  const [error, setError] = useState("");
  const [open, setOpen] = useState(false);
  const stamp = JSON.stringify((material.children ?? []).map((c) => c.params));

  useEffect(() => {
    let live = true;
    const kinds = SHOWN.filter((name) => material.children?.some((c) => c.name === name));
    void callMaterial("material.evaluate", { material: material.id, properties: kinds, T: [refTemperature] })
      .then((answer) => {
        if (!live) return;
        const found = (answer as { properties: Record<string, EvaluatedProperty> }).properties;
        const next: Record<string, Shown> = {};
        for (const name of kinds) {
          const entry = found[name];
          const display = entry?.display;
          if (entry === undefined || display === undefined) continue;
          next[name] = { text: display.split(/\s+/)[0], unit: entry.display_unit, method: entry.method_id };
        }
        setHeld(next);
        setTexts({});
      })
      .catch((err: unknown) => live && setError(refusal(err)));
    return () => {
      live = false;
    };
  }, [material, stamp, refTemperature]);

  const apply = async (name: string) => {
    const text = (texts[name] ?? "").trim();
    const now = held[name];
    if (text === "" || now === undefined || text === now.text) return;
    setError("");
    try {
      const value = BARE.test(text) ? `${text} [${now.unit}]` : text;
      await callMaterial("material.set_method", { material: material.id, property: name, method: "constant", params: { value } });
    } catch (err) {
      setError(`${PROPERTY_LABELS[name]}: ${refusal(err)}`);
    }
  };

  return (
    <div className="guided-options" data-ws="guided-material-edit">
      {SHOWN.filter((name) => held[name] !== undefined).map((name) => (
        <label key={name} className="guided-field">
          <span>{PROPERTY_LABELS[name]}</span>
          <span className="flex items-center gap-1.5">
            <input
              className="field"
              style={{ width: 92 }}
              autoComplete="off"
              spellCheck={false}
              aria-label={`${PROPERTY_LABELS[name]} in ${prettyUnit(held[name].unit)}`}
              title={held[name].method === "constant" ? "A constant" : `From its ${held[name].method.replaceAll("_", " ")} method; a number typed here replaces it with a constant`}
              value={texts[name] ?? held[name].text}
              onChange={(e) => setTexts((t) => ({ ...t, [name]: e.target.value }))}
              onBlur={() => void apply(name)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  void apply(name);
                } else if (e.key === "Escape" && texts[name] !== undefined) {
                  e.preventDefault();
                  setTexts((t) => Object.fromEntries(Object.entries(t).filter(([key]) => key !== name)));
                }
              }}
              data-ws={`guided-material-${name}`}
            />
            <span className="muted text-[11.5px]" style={{ width: 62 }}>
              {prettyUnit(held[name].unit)}
            </span>
          </span>
        </label>
      ))}
      {error !== "" && (
        <p role="alert" className="guided-error">
          {error}
        </p>
      )}
      <div className="flex items-center justify-between gap-2">
        <Note tip="The values at the material's reference temperature, which a run uses throughout.">{`At ${Number(refTemperature.toPrecision(5))} K`}</Note>
        <Button onClick={() => setOpen(true)} data-ws="guided-material-more">
          More…
        </Button>
      </div>
      <Dialog open={open} wide title={`Edit ${material.name}`} onClose={() => setOpen(false)} actions={<Button onClick={() => setOpen(false)}>Close</Button>}>
        <div className="overflow-y-auto pr-1" style={{ maxHeight: "calc(100vh - 320px)" }}>
          <MaterialEditor material={material} />
        </div>
      </Dialog>
    </div>
  );
}
