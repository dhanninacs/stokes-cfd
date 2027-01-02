/**
 * "Start from": what the next run starts with, in the Guided Run card and the Full Run panel alike.
 *
 * One list holds the settings' starting fields and the finished runs (`runStartModel.ts`). Choosing a setting
 * writes it (`solve.configure`); choosing a run only goes with the next press of Run. "Values…" opens the
 * fields it needs under the list.
 */
import { useMemo, useState } from "react";
import type { NodeSummary } from "../api/types";
import { readSetupContext } from "../setup/basicSets";
import { useStore } from "../state/store";
import { useMeshContext } from "./meshRun";
import { configureSolve, useRunContext } from "./runControl";
import { BRING_CHOICES, BRING_TIP, RUN_PREFIX, START_CHOICES, startFields, startRefusal, startRunLabel, startRuns, startValue } from "./runStartModel";
// The `.tsx` is required: `./SchemaFields` would case-match `schemaFields.ts` on Windows and macOS.
import SchemaFields from "./SchemaFields.tsx";
import "./runPanel.css";

function messageOf(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

export default function RunStart({ settings, disabled, className }: { settings: NodeSummary | null; disabled: boolean; className: string }) {
  const tree = useStore((s) => s.tree);
  const runs = useStore((s) => s.run.runs);
  const schema = useStore((s) => s.nodeTypes.solver_settings);
  const startFrom = useRunContext((c) => c.startFrom);
  const energy = useMemo(() => readSetupContext(tree).energy, [tree]);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const engine = typeof settings?.params.engine === "string" ? settings.params.engine : "";
  const finished = useMemo(() => startRuns(runs), [runs]);
  const value = startValue(settings?.params.initial_fields, startFrom, runs);
  const tip = value.startsWith(RUN_PREFIX)
    ? "The next run takes that run's last fields and this set-up's conditions. Another mesh is mapped."
    : (START_CHOICES.find((c) => c.value === value)?.tip ?? "");

  const save = async (name: string, next: unknown) => {
    setErrors((e) => ({ ...e, [name]: "" }));
    try {
      if (settings === null) await configureSolve({});
      await configureSolve({ values: { [name]: next } });
    } catch (err) {
      setErrors((e) => ({ ...e, [name]: messageOf(err) }));
      throw err;
    }
  };
  const choose = (next: string) => {
    if (next.startsWith(RUN_PREFIX)) {
      useRunContext.setState({ startFrom: next.slice(RUN_PREFIX.length) });
      return;
    }
    useRunContext.setState({ startFrom: "" });
    void save("initial_fields", next).catch(() => undefined);
  };
  const away = useMeshContext((c) => c.hosts.some((h) => h.name !== "local"));
  const bring = typeof settings?.params.bring_back === "string" ? settings.params.bring_back : "results";
  const names = startFields(energy).filter((name) => schema?.properties[name] !== undefined);

  return (
    <>
      <label className={className} title={tip}>
        <span>Start from</span>
        <select className="field" aria-label="Start from" value={value} disabled={disabled} onChange={(e) => choose(e.target.value)} data-ws="run-start-from">
          {START_CHOICES.map((choice) => {
            const why = startRefusal(choice.value, engine);
            return (
              <option key={choice.value} value={choice.value} disabled={why !== ""} title={why !== "" ? why : choice.tip}>
                {choice.label}
              </option>
            );
          })}
          {finished.length > 0 && (
            <optgroup label="A finished run">
              {finished.map((run) => (
                <option key={run.id} value={`${RUN_PREFIX}${run.id}`}>
                  {startRunLabel(run)}
                </option>
              ))}
            </optgroup>
          )}
        </select>
      </label>
      {value === "values" && settings !== null && schema !== undefined && (
        <div className="run-start-values" data-ws="run-start-values">
          <SchemaFields
            properties={Object.fromEntries(names.map((name) => [name, schema.properties[name]!]))}
            values={settings.params}
            displays={settings.displays}
            onCommit={save}
            onEdit={(name) => setErrors((e) => ({ ...e, [name]: "" }))}
            nodes={tree}
            disabled={disabled}
            errors={errors}
          />
        </div>
      )}
      {(errors.initial_fields ?? "") !== "" && (
        <p role="alert" className="mesh-error">
          {errors.initial_fields}
        </p>
      )}
      {away && (
        <label className={className} title={BRING_TIP}>
          <span>Bring back</span>
          <select className="field" aria-label="Bring back" value={bring} disabled={disabled} onChange={(e) => void save("bring_back", e.target.value).catch(() => undefined)} data-ws="run-bring-back">
            {BRING_CHOICES.map((choice) => (
              <option key={choice.value} value={choice.value}>
                {choice.label}
              </option>
            ))}
          </select>
        </label>
      )}
      {errors.bring_back !== undefined && errors.bring_back !== "" && (
        <p role="alert" className="mesh-error">
          {errors.bring_back}
        </p>
      )}
    </>
  );
}
