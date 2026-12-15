/**
 * What a free-surface run is read with (ADR-0059): one press shows the surface between the two fluids, a line says
 * whether the run kept its fluid, and the level is read on a wall or at the probed point. Shown on the Guided
 * Results card and the Results panel, above the Time row, and only for a run that has two fluids.
 *
 * The surface is the ordinary iso-surface of the heavier fluid's share at 0.5, so the Iso look's controls, the Time
 * row and the animation export work on it; the viewport cuts it again at each time shown (`viewport/isoLayer.ts`).
 */
import { useEffect, useState } from "react";
import { Waves } from "lucide-react";
import { Note } from "../components/Note";
import { Tooltip } from "../components/Tooltip";
import { Button } from "../components/ui";
import { runLooks } from "../guided/looksControl";
import { useStore } from "../state/store";
import { meshPatchesOf } from "../state/meshPatches";
import { PHASE_FIELD, SURFACE_VALUE, levelLine, volumeLine } from "./freeSurfaceModel";

type Said = { text: string; tip: string };

/** The run's volume line, read when the run ends and every few seconds while it goes. */
export function PhaseVolumeLine({ run, active = false }: { run: string | null; active?: boolean }) {
  const execute = useStore((s) => s.execute);
  const [line, setLine] = useState<ReturnType<typeof volumeLine>>(null);
  useEffect(() => {
    setLine(null);
    if (run === null) return;
    let live = true;
    const ask = () =>
      void execute("run.phase_volume", { run }, { silent: true })
        .then((reply) => live && setLine(volumeLine(reply)))
        .catch(() => undefined);
    ask();
    const timer = active ? window.setInterval(ask, 5000) : 0;
    return () => {
      live = false;
      window.clearInterval(timer);
    };
  }, [run, active, execute]);
  if (line === null) return null;
  return line.bad ? (
    <p role="alert" className="guided-error" title={line.tip} data-ws="phase-volume">
      {line.text}
    </p>
  ) : (
    <Note tip={line.tip} data-ws="phase-volume">
      {line.text}
    </Note>
  );
}

export default function FreeSurfaceResults() {
  const data = useStore((s) => s.results.data);
  const run = data?.run ?? null;
  const time = data?.time ?? 0;
  const twoFluids = data?.fields.some((f) => f.name === PHASE_FIELD) === true;
  const iso = useStore((s) => s.iso);
  const probed = useStore((s) => s.probe.points[0] ?? null);
  const tree = useStore((s) => s.tree);
  const execute = useStore((s) => s.execute);
  const [note, setNote] = useState<Said>({ text: "", tip: "" });
  const [where, setWhere] = useState("");
  const [level, setLevel] = useState<Said | null>(null);

  // The level follows the time shown, as every other reading of the fields does.
  useEffect(() => {
    if (where === "" || run === null || !twoFluids || (where === "point" && probed === null)) {
      setLevel(null);
      return;
    }
    let live = true;
    const at = where === "point" ? { point: [...(probed ?? [])] } : { patch: where };
    void execute("results.liquid_level", { run, ...at }, { silent: true })
      .then((reply) => live && setLevel(levelLine(reply)))
      .catch((err: unknown) => live && setLevel({ text: "No reading", tip: err instanceof Error ? err.message : String(err) }));
    return () => {
      live = false;
    };
  }, [where, run, time, probed, twoFluids, execute]);

  if (run === null || !twoFluids) return null;
  const shown = iso.visible && iso.surface?.field === PHASE_FIELD && iso.surface.value === SURFACE_VALUE;
  const press = () =>
    runLooks(
      shown
        ? [{ kind: "hideIso" }]
        : [{ kind: "contours", contours: null }, { kind: "midSlice", on: false }, { kind: "hideUserSlices" }, { kind: "askIso", field: PHASE_FIELD, value: SURFACE_VALUE }],
      (text, _busy, tip) => setNote({ text, tip: tip ?? "" }),
    );
  const walls = meshPatchesOf(tree);
  return (
    <div className="analyse-time" data-ws="free-surface-results">
      <div className="guided-actions">
        <Tooltip label="The surface between the two fluids, where each has half of the cell; it follows the Time row and the animation" side="top">
          <Button active={shown} aria-pressed={shown} onClick={press} data-ws="free-surface-show">
            <Waves size={14} aria-hidden="true" />
            {shown ? "Hide the free surface" : "Show the free surface"}
          </Button>
        </Tooltip>
      </div>
      {note.text !== "" && <Note tip={note.tip}>{note.text}</Note>}
      <PhaseVolumeLine run={run} />
      <label className="guided-field" title="How high the heavier fluid stands, on a wall or on the vertical through the probed point">
        <span>Level at</span>
        <select className="field" aria-label="Where the liquid level is read" value={where} onChange={(e) => setWhere(e.target.value)} data-ws="free-surface-level-at">
          <option value="">Choose…</option>
          <option value="point">The probed point</option>
          {walls.map((w) => (
            <option key={w.id} value={w.id}>
              {w.name}
            </option>
          ))}
        </select>
      </label>
      {where === "point" && probed === null && <Note tip="Press Probe and click the model; the level is read on the vertical through that point">Probe a point first</Note>}
      {level !== null && (
        <Note tip={level.tip} data-ws="free-surface-level">
          {level.text}
        </Note>
      )}
    </div>
  );
}
