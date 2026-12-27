/**
 * The Parameters window (ADR-0065): every named value of the case in one place, whatever it drives.
 *
 * - A row is a parameter: its name, and a field that takes a number, a quantity or an expression of the others.
 *   Opened, it has a slider, what uses it (each a way to that field), and Remove.
 * - Under them, every other quantity the case has a value for (shape, flow, materials, mesh, solver). Its value is
 *   changed there, and the button beside it makes it a parameter, which the field then follows.
 *
 * It holds no values: `parameter.table` and `study.inputs` are asked again whenever the tree changes, and every
 * change is one command (`parameter.assign`, `.define`, `.promote`, `.rename`, `.remove`), so one undo step. A
 * shape that follows a parameter is built again by the operations themselves, boundaries included.
 */
import { useCallback, useEffect, useMemo, useState } from "react";
import { ChevronRight, Plus, SlidersHorizontal, Trash2, Variable } from "lucide-react";
import { useStore } from "../state/store";
import { latestOperation, operationText } from "../state/operations";
import { Note } from "../components/Note";
import { Button, IconButton } from "../components/ui";
import { prettyUnit } from "../util/units";
import { sliderFill } from "../util/slider";
import { INPUT_GROUPS, headed, type StudyInput } from "./explore/runEngine";
import { useInputs } from "./explore/useRunEngine";
import { caseValues, matching, namesSomething, readParameters, sliderRange, typedValue, usedText, type ParameterRow } from "./parametersModel";
import "./parameters.css";

type Run = (command: string, params: Record<string, unknown>) => Promise<boolean>;

export default function ParametersPanel() {
  const execute = useStore((s) => s.execute);
  const connected = useStore((s) => s.connected);
  const tree = useStore((s) => s.tree);
  const [rows, setRows] = useState<ParameterRow[]>([]);
  const [open, setOpen] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [error, setError] = useState("");
  const inputs = useInputs(tree !== null, tree);
  // What a change set off: a shape takes seconds, and a window that says nothing looks as if it did nothing.
  const building = useStore((s) => latestOperation(s.operations));

  useEffect(() => {
    if (!connected || tree === null) return;
    let live = true;
    execute("parameter.table", {}, { silent: true })
      .then((reply) => live && setRows(readParameters(reply)))
      .catch(() => live && setRows([])); // `execute` has logged it
    return () => {
      live = false;
    };
  }, [execute, connected, tree]);

  /** One change; a refusal is said here, by the field, and not as a toast. True when it was made. */
  const run: Run = useCallback(
    async (command, params) => {
      setError("");
      try {
        await execute(command, params, { silent: true });
        return true;
      } catch (err) {
        setError((err as Error).message);
        return false;
      }
    },
    [execute],
  );

  const shown = useMemo(() => matching(rows, search), [rows, search]);
  const groups = useMemo(() => caseValues(inputs, INPUT_GROUPS, search), [inputs, search]);

  return (
    <section className="params glass" aria-label="Parameters" data-ws="parameters-panel">
      <header className="params-title">
        <SlidersHorizontal size={13} aria-hidden="true" />
        <span className="section-title">Parameters</span>
        <span className="muted params-state" role="status">
          {building !== null ? operationText(building) : rows.length > 0 ? rows.length : ""}
        </span>
      </header>
      <div className="params-search">
        <input className="field" type="search" placeholder="Find a value" aria-label="Find a value" value={search} onChange={(e) => setSearch(e.target.value)} />
      </div>
      {error !== "" && (
        <p className="params-error" role="alert">
          {error}
        </p>
      )}
      <div className="params-body">
        {rows.length === 0 && (
          <Note className="muted params-hint" tip="Name a value here, or press the x beside one of the case's values below to make it a parameter. Any field can then use it by name, in an expression such as D / 2.">
            Named values any field can use.
          </Note>
        )}
        {shown.map((row) => (
          <Row key={row.id} row={row} open={open === row.id} onOpen={() => setOpen(open === row.id ? null : row.id)} run={run} />
        ))}
        <NewRow run={run} />
        {groups.map((g) => (
          <CaseGroup key={g.group} title={g.title} items={g.items} searching={search !== ""} run={run} onMade={setOpen} />
        ))}
      </div>
    </section>
  );
}

/** A field that shows the stored text until it is typed in, and sends what was typed on Enter or on leaving. */
function ValueField({ shown, unit, label, invalid = false, onSend }: { shown: string; unit: string; label: string; invalid?: boolean; onSend: (value: string | number) => Promise<boolean> }) {
  const [typed, setTyped] = useState<string | null>(null);
  const send = async () => {
    if (typed === null) return;
    const value = typedValue(typed, unit);
    if (value === null || typed.trim() === shown) {
      setTyped(null);
      return;
    }
    if (await onSend(value)) setTyped(null);
  };
  return (
    <span className="params-value">
      <input
        className="field mono"
        aria-label={label}
        aria-invalid={invalid || undefined}
        spellCheck={false}
        value={typed ?? shown}
        onChange={(e) => setTyped(e.target.value)}
        onFocus={(e) => e.target.select()}
        onBlur={() => void send()}
        onKeyDown={(e) => {
          if (e.key === "Enter") void send();
          else if (e.key === "Escape") setTyped(null);
        }}
      />
      <span className="params-unit muted">{prettyUnit(unit)}</span>
    </span>
  );
}

/** "25" of "25 mm": the field has its unit beside it. */
const bare = (display: string): string => display.split(" ")[0] ?? "";

function Row({ row, open, onOpen, run }: { row: ParameterRow; open: boolean; onOpen: () => void; run: Run }) {
  const select = useStore((s) => s.select);
  const [name, setName] = useState<string | null>(null);
  const assign = (value: string | number) => run("parameter.assign", { values: { [row.name]: value } });
  const rename = async () => {
    const next = name?.trim() ?? "";
    setName(null);
    if (next !== "" && next !== row.name) await run("parameter.rename", { name: row.name, new_name: next });
  };
  return (
    <div className={`params-row${open ? " open" : ""}`} data-ws={`parameter-${row.name}`}>
      <div className="params-line">
        <button type="button" className="params-open" aria-expanded={open} aria-label={`${open ? "Close" : "Open"} ${row.name}`} onClick={onOpen}>
          <ChevronRight size={12} aria-hidden="true" />
        </button>
        <input
          className="params-name mono"
          aria-label={`Name of ${row.name}`}
          spellCheck={false}
          value={name ?? row.name}
          title={row.description || row.name}
          onChange={(e) => setName(e.target.value)}
          onBlur={() => void rename()}
          onKeyDown={(e) => {
            if (e.key === "Enter") e.currentTarget.blur();
            else if (e.key === "Escape") setName(null);
          }}
        />
        <ValueField shown={row.follows || bare(row.display)} unit={row.follows === "" ? row.unit : ""} label={`Value of ${row.name}`} invalid={row.error !== ""} onSend={assign} />
      </div>
      {row.follows !== "" && row.error === "" && <p className="params-comes muted">= {row.display}</p>}
      {row.error !== "" && <p className="params-comes params-bad">{row.error}</p>}
      {open && (
        <div className="params-more">
          {row.follows === "" && <Slider key={`${row.id}|${row.unit}`} row={row} onSend={assign} />}
          <div className="params-uses">
            <span className="muted">
              {usedText(row)}
              {row.changes !== null && `, changes the ${row.changes}`}
            </span>
            {row.usedBy.map((u) => (
              <button key={`${u.node}${u.label}`} type="button" className="params-use" title={`Go to ${u.label}`} onClick={() => select(u.node)}>
                {u.label}
              </button>
            ))}
          </div>
          <Button variant="ghost" className="params-remove" title={row.usedBy.length > 0 ? "What uses it keeps the value it has now" : undefined} onClick={() => void run("parameter.remove", { name: row.name })}>
            <Trash2 size={12} aria-hidden="true" /> Remove
          </Button>
        </div>
      )}
    </div>
  );
}

/** Drag to try values: the number follows the hand, the case follows when it is let go. */
function Slider({ row, onSend }: { row: ParameterRow; onSend: (value: string | number) => Promise<boolean> }) {
  // The range is the one the row opened with: one that moved with the value would run away from the hand.
  const [range] = useState(() => sliderRange(row.number, row.unit === "" && Number.isInteger(row.number)));
  const [at, setAt] = useState<number | null>(null);
  useEffect(() => setAt(null), [row.number]);
  if (range === null) return null;
  const value = at ?? row.number;
  const send = () => {
    if (at !== null && at !== row.number) void onSend(typedValue(String(at), row.unit)!);
  };
  return (
    <div className="params-slider">
      <input
        type="range"
        className="slider"
        style={sliderFill(value, range.min, range.max)}
        min={range.min}
        max={range.max}
        step={range.step}
        value={value}
        aria-label={`${row.name}, ${prettyUnit(row.unit) || "number"}`}
        onChange={(e) => setAt(Number(e.target.value))}
        onPointerUp={send}
        onKeyUp={send}
      />
      <output className="mono">{Number(value.toPrecision(6))}</output>
    </div>
  );
}

function NewRow({ run }: { run: Run }) {
  const [name, setName] = useState("");
  const [value, setValue] = useState("");
  const ready = name.trim() !== "" && value.trim() !== "";
  const add = async () => {
    if (!ready) return;
    const typed = typedValue(value, "");
    if (typed !== null && (await run("parameter.define", { name: name.trim(), value: typed }))) {
      setName("");
      setValue("");
    }
  };
  const onEnter = (e: { key: string }) => {
    if (e.key === "Enter") void add();
  };
  return (
    <div className="params-new" data-ws="parameter-new">
      <input className="field mono" placeholder="Name" aria-label="New parameter's name" spellCheck={false} value={name} onChange={(e) => setName(e.target.value)} onKeyDown={onEnter} />
      <input className="field mono" placeholder="50 mm or D / 2" aria-label="New parameter's value" spellCheck={false} value={value} onChange={(e) => setValue(e.target.value)} onKeyDown={onEnter} />
      <IconButton label="Add the parameter" disabled={!ready} onClick={() => void add()}>
        <Plus size={14} />
      </IconButton>
    </div>
  );
}

/** One group of the case's own values, folded until it is asked for or searched. */
function CaseGroup({ title, items, searching, run, onMade }: { title: string; items: StudyInput[]; searching: boolean; run: Run; onMade: (id: string) => void }) {
  const execute = useStore((s) => s.execute);
  const [open, setOpen] = useState(false);
  const shown = open || searching;
  const promote = async (input: StudyInput) => {
    try {
      const made = (await execute("parameter.promote", { parameter: input.parameter })) as { id?: unknown };
      if (typeof made.id === "string") onMade(made.id);
    } catch {
      /* `execute` raised the toast */
    }
  };
  return (
    <div className="params-group">
      <button type="button" className="params-group-head" aria-expanded={shown} onClick={() => setOpen(!open)}>
        <ChevronRight size={12} aria-hidden="true" /> {title}
        <span className="muted">{items.length}</span>
      </button>
      {shown &&
        items.map((i) => {
          const follows = i.expression !== undefined && namesSomething(i.expression) ? i.expression : "";
          return (
          <div key={i.parameter} className="params-case">
            <span className="params-case-label" title={headed(i.label)}>
              {headed(i.label)}
            </span>
            <ValueField shown={follows || bare(i.display)} unit={follows === "" ? i.displayUnit : ""} label={i.label} onSend={(value) => run("parameter.assign", { values: { [i.parameter]: value } })} />
            {follows === "" ? (
              <IconButton label={`Make ${i.label} a parameter`} onClick={() => void promote(i)} data-ws="parameter-promote">
                <Variable size={13} />
              </IconButton>
            ) : (
              <span />
            )}
          </div>
          );
        })}
    </div>
  );
}
