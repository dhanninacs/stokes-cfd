/**
 * Boundaries: click a face of the fluid, then say what it is.
 *
 * While this card is open the view picks faces (and puts the pick mode back when the card goes). A picked
 * face set becomes an Inlet (a velocity inlet, with its speed beside the chip), an Outlet (a pressure outlet,
 * with its pressure), a Wall or a Symmetry plane, through the same `boundary.assign` the Assign menu makes.
 * Below, each boundary made so far is listed with its colour, its kind and its value, which can be changed
 * in place, and a cross removes it. Faces nobody assigned become walls when the mesh is made (the case
 * compiler's own rule), and the card says how many. The unit beside a number says what it is, so one Inlet and
 * one Outlet button make every kind of each. A row's "More" opens the kind's other values; its swatch chooses it,
 * and an edit in a chosen row goes to every chosen row of its kind in one undo step. A face the camera cannot see (the far end of a pipe
 * inside solids) is listed under that line, one row each from `boundary.uncovered`, and Pick makes it the
 * live pick so the chips apply to it without orbiting.
 */
import { useEffect, useMemo, useState } from "react";
import { Check, SlidersHorizontal, TriangleAlert, X } from "lucide-react";
import type { ConditionKind, NodeSummary, UncoveredAnswer } from "../../api/types";
import TimeProfileEditor from "../../panels/TimeProfileEditor";
import { VariesToggle, profilableValues } from "../../panels/TimeProfileSection";
import { profileSummary, storedProfiles, varyingOf } from "../../panels/timeProfileModel";
import { useStore } from "../../state/store";
import { readSetupContext, type InlineValue, type SetupContext } from "../../setup/basicSets";
import { boundaryNodes } from "../../panels/boundaryTogether";
import GuidedCard from "../GuidedCard";
import { ErrorLine, Note } from "../controls";
import { assignPickedFaces, removeBoundary, renameBoundary, runSetupFixes, setBoundaryValue } from "../commands";
import { faceRowText, type GuidedStep } from "../guidedModel";
import { fluidBody, readBodies, readBoundaries, unassignedFaces, type BoundaryRow } from "../guidedTree";
import { INLET_UNITS, OUTLET_UNITS, inletUnit, inletValue, outletUnit, outletValue, sharedText } from "../inletUnits";
import { useAction } from "../useAction";
import BoundaryMore from "./BoundaryMore";

/** The pick mode the window was in, put back when the card goes (kept for the one card open at a time). */
let before: "body" | "face" | "edge" | "point" | null = null;

/**
 * **One empty array, not a fresh `[]` per call.** A store selector's result is compared by reference;
 * a selector that makes a new array every time never compares equal, so React re-renders until it
 * gives up ("Maximum update depth exceeded", error #185, the whole window blank). Measured: opening
 * this card on a project with no face picked yet did exactly that.
 */
const NO_FACES: number[] = [];
/** What a row needs of time profiles: the stored ones (for the editor), which vary, which can. */
interface RowProfiles {
  stored: Record<string, unknown>;
  /** The server's `varies`, with the energy switch. */
  varies: readonly string[];
  /** The values the kind varies and uses now (`kind.profiled`); the toggle is offered for these only. */
  profilable: readonly string[];
}
const NO_PROFILES: RowProfiles = { stored: {}, varies: [], profilable: [] };

/** Every boundary's time profiles by id, read from the tree as the rows are. */
function boundaryProfiles(tree: NodeSummary | null, kinds: readonly ConditionKind[], energy: boolean): Map<string, RowProfiles> {
  const out = new Map<string, RowProfiles>();
  const stack: NodeSummary[] = tree ? [tree] : [];
  while (stack.length) {
    const node = stack.pop()!;
    if (node.type === "boundary") {
      const kind = kinds.find((k) => k.id === node.params.kind);
      out.set(node.id, { stored: storedProfiles(node.params), varies: varyingOf(node), profilable: profilableValues(node, kind, energy) });
    }
    if (node.children) stack.push(...node.children);
  }
  return out;
}

function useFacePicking(): void {
  useEffect(() => {
    const state = useStore.getState();
    if (before === null) before = state.pickMode === "face" ? "body" : state.pickMode;
    // Whatever an earlier step picked (the fluid body) would turn into all of its faces; start clean.
    state.clearPick();
    if (state.pickMode !== "face") state.setPickMode("face");
    return () => {
      const back = before;
      before = null;
      const now = useStore.getState();
      if (back !== null && now.pickMode === "face") now.setPickMode(back);
    };
  }, []);
}

/** What `boundary.uncovered` says of the fluid body; asked again when the tree or the set-up check changes. */
function useUncovered(fluidId: string | null): UncoveredAnswer | null {
  const tree = useStore((s) => s.tree);
  const setup = useStore((s) => s.setup);
  const [answer, setAnswer] = useState<UncoveredAnswer | null>(null);
  useEffect(() => {
    const client = useStore.getState().client;
    if (client === null || fluidId === null) {
      setAnswer(null);
      return;
    }
    let live = true;
    client
      .call<UncoveredAnswer>("boundary.uncovered", { part: fluidId, describe: true })
      .then((reply) => live && setAnswer(reply))
      .catch(() => live && setAnswer(null));
    return () => {
      live = false;
    };
  }, [fluidId, tree, setup]);
  return answer;
}

function numberOf(text: string): number | null {
  const trimmed = text.trim();
  if (trimmed === "") return null;
  const n = Number(trimmed);
  return Number.isFinite(n) ? n : null;
}

/** One number of a boundary, edited in place: shown as stored, applied on Enter or blur, Esc puts it back. */
function ValueBox({ label, unit, value, onCommit, fail, className = "" }: { label: string; unit: string; value: number | null; onCommit: (n: number) => void; fail: (message: string) => void; className?: string }) {
  const [draft, setDraft] = useState<string | null>(null);
  const shown = draft ?? (value === null ? "" : String(Number(value.toPrecision(6))));
  const commit = () => {
    const text = draft;
    setDraft(null);
    if (text === null) return;
    const n = numberOf(text);
    if (n === null) {
      fail(`${label} needs a number in ${unit}.`);
      return;
    }
    if (n !== value) onCommit(n);
  };
  return (
    <label className={`guided-bnd-value ${className}`}>
      <input
        className="field"
        inputMode="decimal"
        spellCheck={false}
        autoComplete="off"
        aria-label={`${label} in ${unit}`}
        value={shown}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === "Enter") e.currentTarget.blur();
          if (e.key === "Escape") setDraft(null);
        }}
      />
      <span className="muted">{unit}</span>
    </label>
  );
}

/**
 * An inlet's composition, edited in place (species engine, ADR-0052): 'SPECIES: fraction' pairs, committed on
 * Enter or blur. Empty takes the run's initial mixture; the server checks the text against the mechanism.
 */
function CompositionBox({ label, value, onCommit }: { label: string; value: string; onCommit: (text: string) => void }) {
  const [draft, setDraft] = useState<string | null>(null);
  const commit = () => {
    const text = draft;
    setDraft(null);
    if (text !== null && text.trim() !== value.trim()) onCommit(text.trim());
  };
  return (
    <label className="guided-bnd-value guided-bnd-composition" title="Species and fractions, e.g. 'CH4: 1' or 'O2: 0.21, N2: 0.79'. Empty takes the initial mixture.">
      <input
        className="field"
        spellCheck={false}
        autoComplete="off"
        aria-label={label}
        placeholder="initial mixture"
        value={draft ?? value}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === "Enter") e.currentTarget.blur();
          if (e.key === "Escape") setDraft(null);
        }}
        data-ws="guided-bnd-composition"
      />
    </label>
  );
}

/**
 * A boundary's label, renamed in place: a double-click (or Enter on it) opens the name, Enter or a click away
 * renames the boundary and its patch, Esc keeps the old one. Two inlets were "inlet" and "inlet_2" with no way
 * to say which was the hot one short of Full mode's tree.
 */
function NameBox({ row, action }: { row: BoundaryRow; action: ReturnType<typeof useAction> }) {
  const [draft, setDraft] = useState<string | null>(null);
  if (draft === null) {
    return (
      <span
        className="guided-bnd-name"
        role="button"
        tabIndex={0}
        title={`${row.kindWord} · ${row.name} - double-click to rename`}
        onDoubleClick={() => setDraft(row.name)}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === "F2") setDraft(row.name);
        }}
        data-ws="guided-boundary-name"
      >
        {row.word}
      </span>
    );
  }
  const commit = () => {
    const name = draft.trim();
    setDraft(null);
    if (name === "" || name === row.name) return;
    void action.run(() => renameBoundary(row.id, row.tag, name));
  };
  return (
    <input
      className="field guided-bnd-name"
      autoFocus
      spellCheck={false}
      autoComplete="off"
      aria-label={`New name for ${row.name}`}
      value={draft}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => {
        if (e.key === "Enter") e.currentTarget.blur();
        if (e.key === "Escape") setDraft(null);
      }}
    />
  );
}

/**
 * One boundary of the list: colour, kind, a value to change, and a cross to remove it. A value that may vary
 * in time has the "Varies in time" toggle beside it (ADR-0022 addendum 2026-11-24); it opens the shared
 * profile editor under the row, and a value that varies shows its profile in a few words instead of a number.
 */
function Item({ row, action, context, profiles, node, kind, chosen, empty = false, targets, onChoose }: { row: BoundaryRow; action: ReturnType<typeof useAction>; context: SetupContext; profiles: RowProfiles; node: NodeSummary | undefined; kind: ConditionKind | undefined; chosen: boolean; empty?: boolean; targets: readonly string[]; onChoose: (() => void) | null }) {
  const { energy } = context;
  const species = context.species === true;
  const [more, setMore] = useState(false);
  const moreId = `guided-more-${row.id}`;
  const editable = row.editable;
  const { stored } = profiles;
  const [open, setOpen] = useState<string | null>(null);
  const editorId = `guided-tp-${row.id}`;
  // What varies is the server's answer; the toggle is offered only where the server takes a profile.
  const varies = (name: string) => profiles.varies.includes(name);
  const toggle = (name: string, word: string) =>
    profiles.profilable.includes(name) ? (
      <VariesToggle pressed={varies(name)} expanded={open === name} controls={editorId} name={`${row.name} ${word}`} onClick={() => setOpen(open === name ? null : name)} />
    ) : null;
  const temperature = energy && row.temperature !== null;
  // What the row itself shows: "More" leaves it out, so no value is on screen twice.
  const inRow = [...(editable !== null ? [editable.param] : []), ...(temperature ? ["temperature"] : []), ...(species && row.composition !== null ? ["composition"] : [])];

  return (
    <>
      <li className="guided-bnd" data-ws="guided-boundary" data-kind={row.kind} data-temp={temperature ? "" : undefined} data-varies={profiles.varies.length > 0 || undefined}>
        {onChoose === null ? (
          <span className="guided-swatch" style={row.color !== "" ? { background: row.color } : undefined} aria-hidden="true" />
        ) : (
          <button
            type="button"
            className="guided-swatch no-drag"
            style={row.color !== "" ? { background: row.color } : undefined}
            aria-pressed={chosen}
            aria-label={`Choose ${row.name} to edit it with others`}
            title={chosen ? "Chosen: an edit here goes to every chosen boundary of this kind" : "Choose several to edit them together"}
            onClick={onChoose}
            data-ws="guided-boundary-choose"
          >
            {chosen && <Check size={10} aria-hidden="true" />}
          </button>
        )}
        <NameBox row={row} action={action} />
        {empty && (
          <span className="guided-bnd-empty" role="img" aria-label={`${row.name} has no faces`} title="No faces: pick faces in the view and press its kind again, or delete it" data-ws="guided-boundary-empty">
            <TriangleAlert size={12} aria-hidden="true" />
          </span>
        )}
        {editable !== null && varies(editable.param) ? (
          <span className="tp-summary guided-bnd-summary" title={profileSummary(stored[editable.param], editable.param)} data-ws="guided-profile-summary">
            {profileSummary(stored[editable.param], editable.param)}
          </span>
        ) : editable !== null ? (
          <ValueBox label={`${row.word} ${editable.param}`} unit={editable.unit} value={row.value} fail={action.fail} onCommit={(n) => void action.run(() => setBoundaryValue(targets, editable.param, sentValue(editable, n)))} />
        ) : (
          <span className="muted guided-bnd-value">{row.valueText}</span>
        )}
        {editable !== null && toggle(editable.param, editable.param === "velocity" ? "speed" : editable.param)}
        {temperature &&
          (varies("temperature") ? (
            <span className="tp-summary guided-bnd-temp" title={profileSummary(stored.temperature, "temperature")}>
              {profileSummary(stored.temperature, "temperature")}
            </span>
          ) : (
            <ValueBox className="guided-bnd-temp" label={`${row.word} temperature`} unit="K" value={row.temperature} fail={action.fail} onCommit={(n) => void action.run(() => setBoundaryValue(targets, "temperature", n))} />
          ))}
        {temperature && <span className="guided-bnd-temp-varies">{toggle("temperature", "temperature")}</span>}
        {species && row.composition !== null && (
          <CompositionBox label={`${row.word} composition`} value={row.composition} onCommit={(text) => void action.run(() => setBoundaryValue(targets, "composition", text))} />
        )}
        {node !== undefined && kind !== undefined && (
          <button type="button" className="guided-x no-drag" aria-expanded={more} aria-controls={moreId} aria-label={`More values of ${row.name}`} title="More values, and Copy to" onClick={() => setMore(!more)} data-ws="guided-boundary-more">
            <SlidersHorizontal size={13} aria-hidden="true" />
          </button>
        )}
        <button type="button" className="guided-x no-drag" aria-label={`Remove ${row.name}`} title="Remove this boundary" disabled={action.busy} onClick={() => void action.run(() => removeBoundary(row.id))}>
          <X size={13} aria-hidden="true" />
        </button>
      </li>
      {more && node !== undefined && kind !== undefined && (
        <li id={moreId} className="guided-bnd-editor">
          <BoundaryMore node={node} kind={kind} inRow={inRow} physics={context} targets={targets} />
        </li>
      )}
      {open !== null && (
        <li id={editorId} className="guided-bnd-editor" data-ws="guided-profile-editor">
          <TimeProfileEditor
            key={`${row.id}:${open}`}
            boundaryId={row.id}
            boundaryName={row.name}
            parameter={open}
            constant={open === "temperature" ? row.temperature : row.value}
            stored={stored[open] ?? null}
            onDone={() => setOpen(null)}
          />
        </li>
      )}
    </>
  );
}

/** What a row's number is sent as: in the unit it shows, or as the fraction a percentage is. */
function sentValue(editable: InlineValue, n: number): number | string {
  if (editable.shown === undefined) return n;
  return editable.shown.unit === "" ? Number((n * editable.shown.si).toPrecision(12)) : `${n} [${editable.shown.unit}]`;
}

export default function BoundariesCard({ step }: { step: GuidedStep }) {
  useFacePicking();
  const tree = useStore((s) => s.tree);
  const kinds = useStore((s) => s.conditionKinds);
  const setup = useStore((s) => s.setup);
  const faces = useStore((s) => Object.values(s.picked.faces).reduce((sum, ids) => sum + ids.length, 0));
  const rows = useMemo(() => readBoundaries(tree), [tree]);
  const fluidId = useMemo(() => fluidBody(readBodies(tree))?.id ?? null, [tree]);
  const uncovered = useUncovered(fluidId);
  const open = useMemo(() => (fluidId === null ? { ids: [], more: 0 } : unassignedFaces(uncovered, fluidId)), [uncovered, fluidId]);
  const looks = useMemo(() => new Map((uncovered?.parts.find((p) => p.part === fluidId)?.described ?? []).map((d) => [d.face, d])), [uncovered, fluidId]);
  const pickedHere = useStore((s) => (fluidId === null ? NO_FACES : (s.picked.faces[fluidId] ?? NO_FACES)));
  const action = useAction();
  const context = useMemo(() => readSetupContext(tree), [tree]);
  const energy = context.energy;
  const species = context.species === true;
  // Each boundary's time profiles (ADR-0022 addendum 2026-11-24), by boundary id.
  const profilesById = useMemo(() => boundaryProfiles(tree, kinds, energy), [tree, kinds, energy]);
  const [speed, setSpeed] = useState("0.5");
  const [unitLabel, setUnitLabel] = useState(INLET_UNITS[0]!.label);
  const unit = inletUnit(unitLabel);
  const [temperature, setTemperature] = useState("293.15");
  const [pressure, setPressure] = useState("0");
  const [outLabel, setOutLabel] = useState(OUTLET_UNITS[0]!.label);
  const outUnit = outletUnit(outLabel);
  const nodes = useMemo(() => new Map(boundaryNodes(tree).map((n) => [n.id, n])), [tree]);
  const [chosenIds, setChosenIds] = useState<ReadonlySet<string>>(() => new Set());
  const chosenRows = rows.filter((row) => chosenIds.has(row.id));
  // The boundaries whose tag holds no faces (a re-match that could not place them), as the check names them.
  const emptyIds = useMemo(() => new Set((setup?.findings ?? []).filter((f) => f.code === "setup.empty_tag").flatMap((f) => f.nodes)), [setup]);
  const choose = (id: string) => setChosenIds((held) => new Set(held.has(id) ? [...held].filter((one) => one !== id) : [...held, id]));
  // An edit in a chosen row goes to the chosen rows of its kind; in any other row, to that row alone.
  const targetsOf = (row: BoundaryRow): string[] => (chosenIds.has(row.id) ? chosenRows.filter((one) => one.kind === row.kind).map((one) => one.id) : [row.id]);
  const [composition, setComposition] = useState("");

  const kind = (id: string): ConditionKind | undefined => kinds.find((k) => k.id === id && k.available);
  const entry = uncovered?.parts.find((p) => p.part === fluidId);
  // The server's own list for this body once it has answered: it leaves out the walls a solid shares.
  const loose = entry?.faces ?? setup?.counts.uncovered_faces ?? 0;
  const shared = sharedText(entry?.shared);
  const why = faces === 0 ? "Click a face of the fluid first." : undefined;
  const stale = (setup?.findings ?? []).some((f) => f.code === "setup.stale_tag" && f.fix != null);

  const assign = (id: string, values: () => Record<string, unknown> | string) => {
    if (action.busy) return;
    if (faces === 0) {
      action.fail("Click a face of the fluid first.");
      return;
    }
    const found = kind(id);
    if (found === undefined) {
      action.fail("This server does not offer that kind of boundary.");
      return;
    }
    const given = values();
    if (typeof given === "string") {
      action.fail(given);
      return;
    }
    void action.run(() => assignPickedFaces(found, given));
  };

  const rematch = async () => {
    let lost = { ran: 0, lost: 0, names: [] as string[] };
    const done = await action.run(async () => {
      lost = await runSetupFixes("setup.stale_tag");
    });
    if (done && lost.lost > 0) {
      const which = lost.names.length > 0 ? ` (${lost.names.join(", ")})` : "";
      action.fail(`${lost.lost} ${lost.lost === 1 ? "face was" : "faces were"} not found on the changed part${which}: pick ${lost.lost === 1 ? "it" : "them"} again.`);
    }
  };

  const inlet = () => {
    const flow = inletValue(numberOf(speed), unit);
    if (typeof flow === "string" || !energy) return flow;
    const t = numberOf(temperature);
    if (t === null || t <= 0) return "The inlet needs a temperature above zero, in K.";
    // Species: what the inlet brings in; empty leaves the server's default, the initial mixture.
    return species && composition.trim() !== "" ? { ...flow, temperature: t, composition: composition.trim() } : { ...flow, temperature: t };
  };
  const outlet = () => outletValue(numberOf(pressure), outUnit);

  return (
    <GuidedCard step={step}>
      {stale && (
        <div className="guided-assign-row items-center justify-between">
          <span className="muted text-[11.5px]" title="The part changed after these faces or bodies were picked. Matching finds the same faces on the part as it is now.">
            The part changed since the pick
          </span>
          <button type="button" className="guided-chip no-drag shrink-0 whitespace-nowrap px-3" aria-disabled={action.busy || undefined} onClick={() => void rematch()} data-ws="guided-rematch">
            Match again
          </button>
        </div>
      )}
      <Note tip="Click a face of the fluid in the view, then press what it is: Inlet, Outlet, Wall or Symmetry. Shift-click adds a face to the pick, Ctrl-click adds or removes one, and Esc clears the pick.">
        {faces === 0 ? "Pick a face in the view" : `${faces} ${faces === 1 ? "face" : "faces"} picked · Shift-click adds more`}
      </Note>
      <div className="guided-assign">
        <div className="guided-assign-row">
          <button type="button" className="guided-chip wide no-drag" aria-disabled={faces === 0 || action.busy || undefined} title={why} onClick={() => assign(unit.kind, inlet)} data-ws="guided-inlet">
            Inlet
          </button>
          <label className="guided-bnd-value">
            <input className="field" inputMode="decimal" spellCheck={false} autoComplete="off" aria-label={`Inlet ${unit.word} in ${unit.label}`} value={speed} onChange={(e) => setSpeed(e.target.value)} />
            <select className="field guided-unit" aria-label="Inlet unit" title="A speed, a flow rate or a mass flow through the picked faces together, or the total pressure upstream" value={unitLabel} onChange={(e) => setUnitLabel(e.target.value)} data-ws="guided-inlet-unit">
              {INLET_UNITS.map((u) => (
                <option key={u.label} value={u.label}>
                  {u.label}
                </option>
              ))}
            </select>
          </label>
        </div>
        {energy && (
          <div className="guided-assign-row">
            <span className="muted guided-assign-cap">Inlet temperature</span>
            <label className="guided-bnd-value">
              <input className="field" inputMode="decimal" spellCheck={false} autoComplete="off" aria-label="Inlet temperature in K" value={temperature} onChange={(e) => setTemperature(e.target.value)} data-ws="guided-inlet-temperature" />
              <span className="muted">K</span>
            </label>
          </div>
        )}
        {species && (
          <div className="guided-assign-row">
            <span className="muted guided-assign-cap">Inlet composition</span>
            <label className="guided-bnd-value">
              <input className="field" spellCheck={false} autoComplete="off" aria-label="Inlet composition" placeholder="e.g. CH4: 1 (empty: initial mixture)" value={composition} onChange={(e) => setComposition(e.target.value)} data-ws="guided-inlet-composition" />
            </label>
          </div>
        )}
        <div className="guided-assign-row">
          <button type="button" className="guided-chip wide no-drag" aria-disabled={faces === 0 || action.busy || undefined} title={why} onClick={() => assign(outUnit.kind, outlet)} data-ws="guided-outlet">
            Outlet
          </button>
          <label className="guided-bnd-value">
            <input className="field" inputMode="decimal" spellCheck={false} autoComplete="off" aria-label={`Outlet ${outUnit.word} in ${outUnit.label}`} value={pressure} onChange={(e) => setPressure(e.target.value)} />
            <select className="field guided-unit" aria-label="Outlet unit" title="The pressure there, or the flow it takes: a mass flow or a share of the inflow" value={outLabel} onChange={(e) => setOutLabel(e.target.value)} data-ws="guided-outlet-unit">
              {OUTLET_UNITS.map((u) => (
                <option key={u.label} value={u.label}>
                  {u.label}
                </option>
              ))}
            </select>
          </label>
        </div>
        {outUnit.kind === "pressure_outlet" && Number(pressure) === 0 && <Note tip="Pressures are measured from the operating pressure, 101325 Pa unless you change it under Physics. So 0 Pa here is an opening to the room or the outside air.">0 Pa = ambient air pressure</Note>}
        <div className="guided-assign-row">
          <button type="button" className="guided-chip wide no-drag" aria-disabled={faces === 0 || action.busy || undefined} title={why} onClick={() => assign("wall", () => ({}))} data-ws="guided-wall">
            Wall
          </button>
          <button type="button" className="guided-chip wide no-drag" aria-disabled={faces === 0 || action.busy || undefined} title={why} onClick={() => assign("symmetry", () => ({}))} data-ws="guided-symmetry">
            Symmetry
          </button>
        </div>
      </div>
      {rows.length > 0 && (
        <ul className="guided-bnds" aria-label="Boundaries so far" data-ws="guided-boundaries">
          {rows.map((row) => (
            <Item
              key={row.id}
              row={row}
              action={action}
              context={context}
              profiles={profilesById.get(row.id) ?? NO_PROFILES}
              node={nodes.get(row.id)}
              kind={kinds.find((k) => k.id === row.kind)}
              chosen={chosenIds.has(row.id)}
              empty={emptyIds.has(row.id)}
              targets={targetsOf(row)}
              onChoose={rows.length > 1 ? () => choose(row.id) : null}
            />
          ))}
        </ul>
      )}
      {chosenRows.length > 1 && <Note tip="A value you change in a chosen row is given to every chosen boundary of the same kind, as one step you can undo.">{chosenRows.length} chosen · edits go to their kind</Note>}
      {shared !== "" && <Note tip="These walls touch a solid that is simulated too. Heat passes through them by itself, so they need no boundary.">{shared}</Note>}
      {loose > 0 && (
        <Note tip="A face nobody assigned becomes a wall when the mesh is made.">
          {loose} {loose === 1 ? "face" : "faces"} unassigned · wall by default
        </Note>
      )}
      {loose > 0 && fluidId !== null && open.ids.length > 0 && (
        <ul className="guided-bnds" aria-label="Faces not assigned yet" data-ws="guided-unassigned">
          {open.ids.map((id) => {
            const on = pickedHere.includes(id);
            return (
              <li key={id} className="guided-bnd" data-ws="guided-unassigned-face">
                <span className="guided-face-name">{faceRowText(id, looks.get(id))}</span>
                <button type="button" className="btn no-drag" aria-pressed={on} disabled={action.busy} title="Shift-click picks it with the others" onClick={(e) => useStore.getState().pickFace(fluidId, id, e.shiftKey ? "add" : e.ctrlKey || e.metaKey ? "toggle" : "replace")}>
                  Pick
                </button>
              </li>
            );
          })}
          {open.more > 0 && <li className="muted guided-bnd">and {open.more} more</li>}
        </ul>
      )}
      <ErrorLine text={action.error} />
    </GuidedCard>
  );
}
