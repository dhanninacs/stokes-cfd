/**
 * Radiation, under the Fluid card's heat transfer: which model, the emissivity of the walls and what the gas
 * absorbs, with the server's word on whether it matters for the temperatures set (`solve.radiation_advice`). The
 * same settings as the Solve settings page; a wall's own emissivity is under its "More" in the Boundaries step.
 */
import { useEffect, useMemo, useState } from "react";
import type { NodeSummary, PropertySchema } from "../../api/types";
import { RADIATION_CHOICES, RAY_CHOICES, RADIATION_ENGINE, radiationOn, rayChoice, readAdvice, type RadiationAdvice } from "../../panels/radiationModel";
import { configureSolve } from "../../panels/runControl";
// The `.tsx` is required: `SchemaFields` would case-match `schemaFields.ts` on Windows and macOS.
import SchemaFields from "../../panels/SchemaFields.tsx";
import { useStore } from "../../state/store";
import { messageOf } from "../commands";
import { Chips, ErrorLine, Note } from "../controls";
import { useAction } from "../useAction";

const SETTLE_MS = 350;

export default function RadiationOptions({ settings }: { settings: NodeSummary }) {
  const schema = useStore((s) => s.nodeTypes.solver_settings);
  const tree = useStore((s) => s.tree);
  const connected = useStore((s) => s.connected);
  const execute = useStore((s) => s.execute);
  const action = useAction();
  const [advice, setAdvice] = useState<RadiationAdvice | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const model = typeof settings.params.radiation === "string" ? settings.params.radiation : "none";
  const on = radiationOn(model);

  useEffect(() => {
    if (!connected || tree === null) return;
    let live = true;
    const timer = window.setTimeout(() => {
      execute("solve.radiation_advice", {}, { silent: true })
        .then((raw) => live && setAdvice(readAdvice(raw)))
        .catch(() => live && setAdvice(null));
    }, SETTLE_MS);
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [tree, connected, execute]);

  const fields = useMemo(() => {
    const out: Record<string, PropertySchema> = {};
    for (const name of on ? ["wall_emissivity", "absorption_coefficient"] : []) {
      const own = schema?.properties[name];
      if (own !== undefined) out[name] = own as PropertySchema;
    }
    return out;
  }, [schema, on]);

  const set = (values: Record<string, unknown>) => action.run(async () => void (await configureSolve({ values })));
  const commit = async (name: string, value: unknown) => {
    setErrors((e) => ({ ...e, [name]: "" }));
    try {
      await configureSolve({ values: { [name]: value } });
    } catch (err) {
      setErrors((e) => ({ ...e, [name]: messageOf(err) }));
      throw err;
    }
  };

  if (settings.params.engine !== RADIATION_ENGINE) return null;
  return (
    <div data-ws="guided-radiation">
      <span className="guided-cap">Radiation</span>
      <Chips<string> label="Radiation" value={model} choices={RADIATION_CHOICES} busy={action.busy} onChange={(value) => void set({ radiation: value })} wide />
      {advice !== null && (
        <div className="guided-readout mt-1" data-ok={advice.verdict === "matters" && !on ? "false" : undefined} data-ws="radiation-advice" data-verdict={advice.verdict}>
          <span title={advice.detail}>{advice.suggestion}</span>
        </div>
      )}
      {on && (
        <SchemaFields properties={fields} values={settings.params} displays={settings.displays} onCommit={commit} onEdit={(name) => setErrors((e) => ({ ...e, [name]: "" }))} nodes={tree} errors={errors} disabled={action.busy} />
      )}
      {model === "fvDOM" && (
        <>
          <span className="guided-cap">Ray directions</span>
          <Chips<string>
            label="Ray directions"
            value={rayChoice(settings.params)}
            choices={RAY_CHOICES}
            busy={action.busy}
            onChange={(value) => {
              const chosen = RAY_CHOICES.find((c) => c.value === value);
              if (chosen !== undefined) void set({ radiation_azimuthal: chosen.azimuthal, radiation_polar: chosen.polar });
            }}
          />
        </>
      )}
      {on && <Note tip="A wall or a solid with its own emissivity uses that instead: open More on a wall in the Boundaries step. An opening can have a radiation temperature there too.">Walls can have their own emissivity</Note>}
      <ErrorLine text={action.error} />
    </div>
  );
}
