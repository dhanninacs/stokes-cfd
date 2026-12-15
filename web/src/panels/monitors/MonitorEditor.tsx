/**
 * The form of one monitor: what is measured, where, and whether it may end the run. Add and Save are one command,
 * so one undo step; the server's sentence shows under the form when it refuses.
 */
import { useState } from "react";
import { Crosshair } from "lucide-react";
import { Button, Switch } from "../../components/ui";
import { Chips, ErrorLine, Note } from "../../guided/controls";
import { useAction } from "../../guided/useAction";
import { useStore } from "../../state/store";
import {
  KIND_WORDS,
  PART_WORDS,
  QUANTITY_WORDS,
  SURFACE_WORDS,
  VOLUME_WORDS,
  draftOf,
  draftParams,
  emptyDraft,
  fieldText,
  type BoundaryRef,
  type MonitorDraft,
  type MonitorKind,
  type MonitorList,
  type UserMonitor,
} from "./monitorApi";
import { requestPick, usePickWant, type PickWant } from "./viewPick";

type Triple = [string, string, string];
type Point = [number, number, number];
const AXES = ["x", "y", "z"] as const;

function Select({ label, value, words, onChange, ws }: { label: string; value: string; words: Readonly<Record<string, string>>; onChange: (v: string) => void; ws: string }) {
  return (
    <label className="guided-field">
      <span>{label}</span>
      <select className="field" aria-label={label} value={value} onChange={(e) => onChange(e.target.value)} data-ws={ws}>
        {Object.entries(words).map(([v, word]) => (
          <option key={v} value={v}>
            {word}
          </option>
        ))}
      </select>
    </label>
  );
}

function TextBox({ label, value, onChange, ws, title, placeholder }: { label: string; value: string; onChange: (v: string) => void; ws: string; title?: string; placeholder?: string }) {
  return (
    <label className="guided-field" title={title}>
      <span>{label}</span>
      <input className="field" spellCheck={false} autoComplete="off" aria-label={label} value={value} placeholder={placeholder} onChange={(e) => onChange(e.target.value)} data-ws={ws} />
    </label>
  );
}

function ThreeBoxes({ label, value, onChange, ws, title }: { label: string; value: Triple; onChange: (v: Triple) => void; ws: string; title?: string }) {
  return (
    <div className="guided-field" role="group" aria-label={label} title={title}>
      <span>{label}</span>
      <div className="monitor-xyz">
        {AXES.map((axis, i) => (
          <input
            key={axis}
            className="field"
            spellCheck={false}
            autoComplete="off"
            aria-label={`${label}, ${axis}`}
            placeholder={axis}
            value={value[i]}
            onChange={(e) => onChange(value.map((v, j) => (j === i ? e.target.value : v)) as Triple)}
            data-ws={`${ws}-${axis}`}
          />
        ))}
      </div>
    </div>
  );
}

function PickButton({ want, onPoint, tip }: { want: PickWant; onPoint: (p: Point) => void; tip: string }) {
  const waiting = usePickWant() === want;
  return (
    <Button active={waiting} aria-pressed={waiting} title={tip} onClick={() => requestPick(want, onPoint)} data-ws={`monitor-pick-${want}`}>
      <Crosshair size={13} aria-hidden="true" />
      {waiting ? "Click the model…" : "Pick in view"}
    </Button>
  );
}

interface ChipsProps {
  label: string;
  chosen: readonly string[];
  choices: readonly BoundaryRef[];
  onChange: (ids: string[]) => void;
  want: PickWant;
  onPoint: (p: Point) => void;
}

function BoundaryChips({ label, chosen, choices, onChange, want, onPoint }: ChipsProps) {
  return (
    <div role="group" aria-label={label}>
      <span className="muted">{label}</span>
      <div className="guided-chips monitor-boundaries">
        {choices.map((b) => {
          const on = chosen.includes(b.id);
          return (
            <button
              key={b.id}
              type="button"
              className="guided-chip no-drag"
              aria-pressed={on}
              title={b.kind.replace(/_/g, " ")}
              onClick={() => onChange(on ? chosen.filter((id) => id !== b.id) : [...chosen, b.id])}
            >
              <span>{b.name}</span>
            </button>
          );
        })}
      </div>
      {choices.length === 0 && <Note tip="Give the model's faces conditions first; they are listed here.">No boundaries yet</Note>}
      <PickButton want={want} onPoint={onPoint} tip="Click a surface of the model to add its boundary" />
    </div>
  );
}

interface EditorProps {
  /** The monitor to change, or null to add one. */
  monitor: UserMonitor | null;
  list: MonitorList;
  boundaries: readonly BoundaryRef[];
  regions: readonly { id: string; name: string }[];
  onDone: () => void;
}

export default function MonitorEditor({ monitor, list, boundaries, regions, onDone }: EditorProps) {
  const execute = useStore((s) => s.execute);
  const action = useAction();
  const [draft, setDraft] = useState<MonitorDraft>(() => (monitor === null ? emptyDraft("surface") : draftOf(monitor)));
  const change = (next: Partial<MonitorDraft>) => setDraft((d) => ({ ...d, ...next }));
  const choices = draft.kind === "force" ? boundaries.filter((b) => b.kind === "wall") : boundaries;
  const fields = Object.fromEntries(list.fields.map((f) => [f.name, fieldText(f.name, f.unit)]));
  const noField = draft.kind === "force" || (draft.kind === "surface" && draft.operation === "flow_rate");
  const moment = draft.quantity.startsWith("moment");
  const difference = draft.kind === "surface" && draft.operation === "difference";

  const ask = async (point: Point) => (await execute("monitor.pick", { point }, { silent: true })) as { boundary: { id: string; name: string } | null; inside: number[] | null };
  const pickPoint = (point: Point) =>
    void action.run(async () => {
      const { inside } = await ask(point);
      if (inside === null) throw new Error("There is no fluid behind that click; pick another face or type the point.");
      change({ position: inside.map((v) => String(Number((v * 1000).toPrecision(6)))) as Triple });
    });
  const pickSurface = (param: "boundaries" | "against") => (point: Point) =>
    void action.run(async () => {
      const { boundary } = await ask(point);
      if (boundary === null) throw new Error("That face has no boundary; give it a condition first.");
      if (!choices.some((b) => b.id === boundary.id)) throw new Error(`${boundary.name} is not a wall; a force needs walls.`);
      setDraft((d) => (d[param].includes(boundary.id) ? d : { ...d, [param]: [...d[param], boundary.id] }));
    });

  const save = () => {
    const built = draftParams(draft);
    if ("error" in built) {
      action.fail(built.error);
      return;
    }
    const call = monitor === null ? () => execute("monitor.create", built.params, { silent: true }) : () => execute("monitor.set", { monitor: monitor.id, ...built.params }, { silent: true });
    void action.run(call).then((ok) => ok && onDone());
  };

  const whyNoStop = list.duringRun ? "A transient run ends at its end time" : "This solver reads monitors after the run";
  return (
    <div className="mesh-fields" data-ws="monitor-editor">
      <Chips<MonitorKind>
        label="What to monitor"
        value={draft.kind}
        choices={(Object.keys(KIND_WORDS) as MonitorKind[]).map((value) => ({ value, label: KIND_WORDS[value] }))}
        onChange={(kind) => change({ kind, operation: kind === "volume" ? "average" : "area_average", boundaries: [], against: [] })}
      />
      <TextBox label="Name" value={draft.name} onChange={(name) => change({ name })} ws="monitor-name" placeholder="automatic" title="Letters, digits and underscores; empty takes a name from what it measures" />
      {draft.kind === "surface" && <Select label="Operation" value={draft.operation} words={SURFACE_WORDS} onChange={(operation) => change({ operation })} ws="monitor-operation" />}
      {draft.kind === "volume" && <Select label="Operation" value={draft.operation} words={VOLUME_WORDS} onChange={(operation) => change({ operation })} ws="monitor-operation" />}
      {!noField && <Select label="Field" value={draft.field} words={fields} onChange={(field) => change({ field })} ws="monitor-field" />}
      {draft.kind === "volume" && regions.length > 1 && (
        <Select label="Region" value={draft.region} words={{ "": "Choose…", ...Object.fromEntries(regions.map((r) => [r.id, r.name])) }} onChange={(region) => change({ region })} ws="monitor-region" />
      )}
      {draft.kind === "point" && (
        <>
          <ThreeBoxes label="Position (mm)" value={draft.position} onChange={(position) => change({ position })} ws="monitor-position" title="Millimetres, or a quantity such as 2 [in]" />
          <PickButton want="point" onPoint={pickPoint} tip="Click a face: the point goes halfway through the fluid behind it, such as a pipe's axis" />
        </>
      )}
      {(draft.kind === "surface" || draft.kind === "force") && (
        <BoundaryChips
          label={draft.kind === "force" ? "Walls" : difference ? "From" : "Boundaries"}
          chosen={draft.boundaries}
          choices={choices}
          onChange={(ids) => change({ boundaries: ids })}
          want="boundaries"
          onPoint={pickSurface("boundaries")}
        />
      )}
      {difference && <BoundaryChips label="Minus" chosen={draft.against} choices={choices} onChange={(ids) => change({ against: ids })} want="against" onPoint={pickSurface("against")} />}
      {draft.kind === "force" && (
        <>
          <Select label="Quantity" value={draft.quantity} words={QUANTITY_WORDS} onChange={(q) => change({ quantity: q })} ws="monitor-quantity" />
          <Select label="Part" value={draft.part} words={PART_WORDS} onChange={(part) => change({ part })} ws="monitor-part" />
          <ThreeBoxes
            label={moment ? "Axis" : "Direction"}
            value={draft.direction}
            onChange={(direction) => change({ direction })}
            ws="monitor-direction"
            title="The force of the fluid on the wall along this direction; its length does not matter"
          />
          {moment && <ThreeBoxes label="Centre (mm)" value={draft.centre} onChange={(centre) => change({ centre })} ws="monitor-centre" />}
          {draft.quantity.endsWith("_coefficient") && (
            <>
              <TextBox label="Velocity (m/s)" value={draft.velocity} onChange={(velocity) => change({ velocity })} ws="monitor-ref-velocity" title="The reference velocity V of F / (½ ρ V² A)" />
              <TextBox label="Area (mm²)" value={draft.area} onChange={(area) => change({ area })} ws="monitor-ref-area" title="The reference area A" />
              {moment && <TextBox label="Length (mm)" value={draft.length} onChange={(length) => change({ length })} ws="monitor-ref-length" title="The reference length L of a moment coefficient" />}
              <TextBox label="Density (kg/m³)" value={draft.density} onChange={(density) => change({ density })} ws="monitor-ref-density" placeholder="the fluid's" title="The reference density; empty takes the fluid's own" />
            </>
          )}
        </>
      )}
      <div title={list.canStop || draft.stop ? "End the run once the value has settled" : whyNoStop}>
        <Switch checked={draft.stop} disabled={!list.canStop && !draft.stop} label="Stop when steady" onChange={(stop) => change({ stop })} />
      </div>
      {draft.stop && <TextBox label="Tolerance" value={draft.tolerance} onChange={(tolerance) => change({ tolerance })} ws="monitor-tolerance" title="Settled: the value moved by less than this fraction of itself" />}
      <TextBox label="Over iterations" value={draft.window} onChange={(window) => change({ window })} ws="monitor-window" title="The iterations the final average covers, and that a stop is judged over" />
      <div className="guided-actions">
        <Button variant="primary" disabled={action.busy} onClick={save} data-ws="monitor-save">
          {monitor === null ? "Add monitor" : "Save"}
        </Button>
        <Button variant="ghost" onClick={onDone} data-ws="monitor-cancel">
          Cancel
        </Button>
      </div>
      <ErrorLine text={action.error} />
    </div>
  );
}
