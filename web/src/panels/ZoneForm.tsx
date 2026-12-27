/**
 * One body zone's form, the same in Guided mode and on the zone's own page: the fields its kind reads
 * (`zone.list`'s `uses`), the pressure-drop curve with its fit, and the walls that turn with a rotating zone.
 */
import { useEffect, useMemo, useState } from "react";
import type { PropertySchema } from "../api/types";
import { Note } from "../components/Note";
import { findNode, useStore } from "../state/store";
import SchemaFields from "./SchemaFields.tsx";
import { curveText, figure, parseCurve, type Zone } from "./zonesModel";

/** The parameters with an editor of their own here. */
const OWN_EDITOR: ReadonlySet<string> = new Set(["curve", "stationary"]);

/** How a zone is given, in words: `perforated_plate` is the stored value. */
function optionLabel(_name: string, value: string): string {
  return value.replaceAll("_", " ");
}

function messageOf(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

export default function ZoneForm({ zone, disabled = false }: { zone: Zone; disabled?: boolean }) {
  const execute = useStore((s) => s.execute);
  const refresh = useStore((s) => s.refresh);
  const schema = useStore((s) => s.nodeTypes[zone.kind]);
  const node = useStore((s) => findNode(s.tree, zone.id));
  const [errors, setErrors] = useState<Record<string, string>>({});
  const fields = useMemo(() => {
    const names = [...(schema?.properties.given !== undefined ? ["given"] : []), ...zone.uses.filter((name) => !OWN_EDITOR.has(name))];
    return Object.fromEntries(names.flatMap((name): [string, PropertySchema][] => (schema?.properties[name] !== undefined ? [[name, schema.properties[name]]] : [])));
  }, [schema, zone.uses]);
  if (node === null) return null;

  const commit = async (name: string, value: unknown) => {
    setErrors((e) => ({ ...e, [name]: "" }));
    try {
      // One axis of a vector is a parameter of its own (`origin.x`); the rest go through the zone's command.
      if (name.includes(".")) await execute("parameter.set", { node: zone.id, name, value }, { silent: true });
      else await execute("zone.set", { zone: zone.id, [name]: value }, { silent: true });
      await refresh();
    } catch (err) {
      setErrors((e) => ({ ...e, [name]: messageOf(err) }));
      throw err;
    }
  };
  const quietly = (name: string, value: unknown) => {
    void commit(name, value).catch(() => {
      /* the sentence is under the field */
    });
  };
  const standing = zone.walls.filter((w) => w.state === "still").map((w) => w.ref);

  return (
    <div className="flex flex-col gap-2" data-ws="zone-form">
      {zone.problem !== "" && (
        <p role="status" className="task-warning-text" data-ws="zone-problem">
          {zone.problem}
        </p>
      )}
      {zone.inside && <Note tip={`${zone.bodyName} only marks a volume of the fluid: the flow passes through its faces. It needs snappyHexMesh, or structured blocks when both are square.`}>A volume inside the flow</Note>}
      <SchemaFields properties={fields} values={node.params} displays={node.displays} status={node.status} onCommit={commit} onEdit={(name) => setErrors((e) => ({ ...e, [name]: "" }))} disabled={disabled} errors={errors} optionLabel={optionLabel} />
      {zone.uses.includes("curve") && <CurveField stored={node.params.curve} disabled={disabled} error={errors.curve ?? ""} onCommit={(points) => quietly("curve", points)} />}
      {zone.fit !== null && <FitReadout zone={zone} />}
      {zone.uses.includes("stationary") && (
        <div data-ws="zone-walls">
          <Note tip="The no-slip walls inside the body. A round casing about the axis stands still; a wall only partly inside has to be split or left standing.">
            {zone.walls.length === 0 ? "No walls inside the body yet" : "Walls that turn with it"}
          </Note>
          {zone.walls.map((wall) => (
            <label key={wall.ref} className="mb-1 flex items-center gap-2 text-[12.5px]">
              <input
                type="checkbox"
                checked={wall.state !== "still"}
                disabled={disabled}
                onChange={(e) => quietly("stationary", e.target.checked ? standing.filter((ref) => ref !== wall.ref) : [...standing, wall.ref])}
              />
              {wall.patch}
              {wall.state === "partly" && <span className="task-warning-text">only partly inside</span>}
            </label>
          ))}
          {(errors.stationary ?? "") !== "" && <p className="task-warning-text">{errors.stationary}</p>}
        </div>
      )}
    </div>
  );
}

/** The curve as text, a point a line, sent when the field is left. */
function CurveField({ stored, disabled, error, onCommit }: { stored: unknown; disabled: boolean; error: string; onCommit(points: [number, number][]): void }) {
  const kept = curveText(stored);
  const [text, setText] = useState(kept);
  const [wrong, setWrong] = useState("");
  useEffect(() => setText(kept), [kept]);
  const leave = () => {
    const read = parseCurve(text);
    setWrong(read.error);
    if (read.error === "" && curveText(read.points) !== kept) onCommit(read.points);
  };
  return (
    <label className="flex flex-col gap-1 text-[12.5px]" title="A point a line: the velocity before the body in m/s, then the pressure drop in Pa">
      <span>Velocity [m/s], pressure drop [Pa]</span>
      <textarea className="field mono" style={{ height: "auto" }} rows={5} placeholder={"0.5, 12\n1, 40"} spellCheck={false} value={text} disabled={disabled} onChange={(e) => setText(e.target.value)} onBlur={leave} data-ws="zone-curve" />
      {(wrong || error) !== "" && <span className="task-warning-text">{wrong || error}</span>}
    </label>
  );
}

/** The coefficients the server worked out, and each point given against the fit. */
function FitReadout({ zone }: { zone: Zone }) {
  const fit = zone.fit;
  if (fit === null) return null;
  return (
    <div className="text-[12.5px]" data-ws="zone-fit">
      <p className="m-0">
        <span className="muted">Darcy</span> {figure(fit.darcy)} 1/m² <span className="muted">Forchheimer</span> {figure(fit.forchheimer)} 1/m
      </p>
      {fit.points.length > 0 && (
        <>
          <table className="w-full text-left" aria-label="Given and fitted">
            <thead>
              <tr>
                <th>m/s</th>
                <th>Given, Pa</th>
                <th>Fit, Pa</th>
              </tr>
            </thead>
            <tbody>
              {fit.points.map(([v, given, fitted], i) => (
                <tr key={i}>
                  <td>{figure(v)}</td>
                  <td>{figure(given)}</td>
                  <td>{figure(fitted)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <Note tip="The largest difference of a point from the fitted curve, over the point. A large one means the curve is not of this form.">Worst point {(100 * fit.maxError).toFixed(1)} % off</Note>
        </>
      )}
    </div>
  );
}
