/**
 * The material editor: one property at a time with its method, that method's numbers or table, its valid
 * range and its curve; then the reference state, what the check found with a button that puts it right, and
 * what can be done with the whole material. It is the material's page in Full and the "More…" dialog in Guided.
 *
 * Everything is a command: the form is a draft until Apply sends one `material.set_method` (one undo
 * step), and the curve is what `material.evaluate` answers for the material as it is stored.
 */
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { ChartSpline, Copy, Download, RefreshCw, Save } from "lucide-react";
import type { NodeSummary } from "../api/types";
import { Note } from "../components/Note";
import { Button, Segmented } from "../components/ui";
import { useStore } from "../state/store";
import { prettyUnit } from "../util/units";
import { callMaterial, curveOf, exportMaterial, findingsOf, methodsFor, refusal } from "./materialApi";
import {
  PROPERTY_LABELS,
  RANGE,
  coefficientHint,
  draftOf,
  isTable,
  methodCall,
  paramLabel,
  sweepsOf,
  TABLE_PARAMS,
  type Draft,
  type Evaluated,
  type MaterialFinding,
  type MaterialMethod,
  type MethodParam,
  type Sweep,
} from "./materialEditorModel";
import MaterialFit from "./MaterialFit";
import { FITTED, isStoredPoints, percent } from "./materialFitModel";
import MaterialPlot from "./MaterialPlot";
import MaterialTable from "./MaterialTable";
import SchemaFields from "./SchemaFields.tsx";

const SWEEP_LABELS: Readonly<Record<Sweep, string>> = { temperature: "Temperature", pressure: "Pressure", strain_rate: "Strain rate" };
const STATE: ReadonlySet<string> = new Set(["T_ref", "p_ref", "T_min", "T_max"]);
const FIT_STATE: ReadonlySet<string> = new Set([...STATE, "phase", "tolerance", "max_degree"]);

function propertiesOf(material: NodeSummary): NodeSummary[] {
  return (material.children ?? []).filter((c) => c.type === "property" && c.name in PROPERTY_LABELS);
}

/** Something that changes with every edit of the material or of a property of it. */
function stampOf(material: NodeSummary): string {
  return JSON.stringify([material.params, (material.children ?? []).map((c) => [c.params, c.status])]);
}

function ErrorText({ text }: { text: string }) {
  return text === "" ? null : (
    <div role="alert" className="text-[12px]" style={{ color: "var(--danger)" }}>
      {text}
    </div>
  );
}

function Row({ label, tip, unit, children }: { label: string; tip: string; unit: string; children: ReactNode }) {
  return (
    // The label goes over its field where the panel is too narrow for both.
    <label className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[12.5px]" title={tip}>
      <span className="grow basis-[150px]">{label}</span>
      <span className="flex grow basis-[190px] items-center gap-2">
        {children}
        {unit !== "" && <span className="muted shrink-0 text-[11.5px]">{prettyUnit(unit)}</span>}
      </span>
    </label>
  );
}

/** One property: its method, the method's form and its curve. */
function PropertyForm({ material, node, methods, stamp }: { material: NodeSummary; node: NodeSummary; methods: readonly MaterialMethod[]; stamp: string }) {
  const units = useStore((s) => s.units);
  const system = useStore((s) => s.project?.display_units ?? "si");
  const label = PROPERTY_LABELS[node.name] ?? node.name;
  const offered = useMemo(() => methods.filter((m) => m.property === node.name && m.available), [methods, node.name]);
  const applied = offered.find((m) => m.id === node.params.method);
  const [chosen, setChosen] = useState<string | null>(null);
  const method = offered.find((m) => m.id === chosen) ?? applied;

  const seed = useMemo(() => {
    const unitOf = (d: string) => units?.dimensions[d]?.display[system] ?? units?.dimensions[d]?.si_unit ?? "";
    const siOf = (d: string) => units?.dimensions[d]?.si_unit ?? "";
    return method === undefined ? null : draftOf(node, method, unitOf, siOf);
  }, [node, method, units, system]);
  const [edited, setEdited] = useState<Draft | null>(null);
  const [error, setError] = useState<{ text: string; param: string }>({ text: "", param: "" });
  const [busy, setBusy] = useState(false);
  const [fitting, setFitting] = useState(false);
  // Another method, or the model changed under the form (Apply, an undo): the form follows what is stored.
  useEffect(() => {
    setEdited(null);
    setError({ text: "", param: "" });
  }, [seed]);

  const draft = edited ?? seed;
  const dirty = edited !== null || (method !== undefined && method.id !== applied?.id);
  const library = typeof node.meta?.library === "object" && node.meta.library !== null;
  const fitted = material.params.source === "library";

  const apply = async () => {
    if (draft === null || method === undefined || busy) return;
    const call = methodCall(draft, method);
    if ("error" in call) return setError({ text: call.error, param: call.param });
    setBusy(true);
    try {
      await callMaterial("material.set_method", { material: material.id, ...call.params });
      setChosen(null);
      setEdited(null);
      setError({ text: "", param: "" });
    } catch (err) {
      setError({ text: refusal(err), param: "" });
    } finally {
      setBusy(false);
    }
  };
  const revert = () => {
    setChosen(null);
    setEdited(null);
    setError({ text: "", param: "" });
  };
  /** A table to start from: the property's present curve at eleven temperatures, as the server evaluates it. */
  const sample = async () => {
    if (draft === null) return;
    setBusy(true);
    try {
      const found = (await callMaterial("material.evaluate", { material: material.id, properties: [node.name], count: 11 })) as Evaluated;
      const values = (found.properties[node.name]?.method ?? []) as (number | null)[];
      const rows = found.x.flatMap((t, i): [string, string][] => (typeof values[i] === "number" ? [[String(Number(t.toPrecision(6))), String(values[i])]] : []));
      setEdited({ ...draft, table: rows, tableUnits: [found.x_unit, found.properties[node.name]?.unit ?? ""] });
    } catch (err) {
      setError({ text: refusal(err), param: "" });
    } finally {
      setBusy(false);
    }
  };

  if (fitting) return <MaterialFit material={material} node={node} onClose={() => setFitting(false)} />;
  if (draft === null || method === undefined) return <Note tip="The stored method is not one this version can edit.">No editable method</Note>;
  const field = (param: MethodParam) => {
    const array = param.kind === "array";
    return (
      <Row key={param.name} label={paramLabel(param.name, method.id)} tip={param.name === "coefficients" ? `${param.doc} ${coefficientHint(method.id)}` : param.doc} unit={array && param.name === "coefficients" ? "" : (draft.units[param.name] ?? "")}>
        <input
          className={`field mono ${error.param === param.name ? "error" : ""}`}
          autoComplete="off"
          spellCheck={false}
          placeholder={param.name === "coefficients" ? coefficientHint(method.id) : param.required ? "" : "none"}
          aria-label={`${label}: ${paramLabel(param.name, method.id)}`}
          aria-invalid={error.param === param.name}
          value={draft.texts[param.name] ?? ""}
          onChange={(e) => setEdited({ ...draft, texts: { ...draft.texts, [param.name]: e.target.value } })}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              void apply();
            }
          }}
        />
      </Row>
    );
  };
  const tableParam = method.params.find((p) => p.name === "table_values");
  const choices = (dimension: string | null | undefined): string[] => {
    const held = dimension == null ? undefined : units?.dimensions[dimension];
    return held === undefined ? [""] : [...new Set([held.si_unit, ...Object.values(held.display)])];
  };
  return (
    <div className="space-y-2" data-ws="material-property" data-property={node.name}>
      <Row label="Method" tip={`How the ${label.toLowerCase()} depends on temperature, pressure or strain rate`} unit="">
        <select className="field" aria-label={`${label} method`} value={method.id} disabled={busy} onChange={(e) => setChosen(e.target.value)} data-ws="material-method">
          {offered.map((m) => (
            <option key={m.id} value={m.id}>
              {m.label}
            </option>
          ))}
        </select>
      </Row>
      {method.note !== "" && <Note tip={method.note}>How it is worked out</Note>}
      {method.params.filter((p) => !TABLE_PARAMS.has(p.name)).map(field)}
      {isTable(method) && (
        <>
          {draft.table.length === 0 && (
            <Button onClick={() => void sample()} disabled={busy} title="Fill the table with the property's present values">
              Start from the present curve
            </Button>
          )}
          <MaterialTable
            rows={draft.table}
            units={draft.tableUnits}
            choices={[choices("temperature"), choices(tableParam?.dimension)]}
            valueLabel={label}
            disabled={busy}
            onRows={(table) => setEdited({ ...draft, table })}
            onUnits={(tableUnits) => setEdited({ ...draft, tableUnits })}
          />
        </>
      )}
      {node.name !== "molar_mass" && node.name !== "formation_enthalpy" && RANGE.map(field)}
      <ErrorText text={error.text} />
      <div className="flex flex-wrap gap-1.5">
        {dirty && (
          <>
            <Button variant="primary" onClick={() => void apply()} disabled={busy} data-ws="material-apply">
              Apply
            </Button>
            <Button onClick={revert} disabled={busy}>
              Revert
            </Button>
          </>
        )}
        {!dirty && FITTED.has(node.name) && !(material.params.kind === "solid" && node.name === "density") && (
          <Button disabled={busy} onClick={() => setFitting(true)} title="Paste measured values and fit them" data-ws="material-fit-open">
            <ChartSpline size={13} /> {isStoredPoints(node.meta?.data) ? "Edit the measured points" : "Fit measured points"}
          </Button>
        )}
        {!dirty && fitted && library && node.meta?.detached === true && (
          <Button
            disabled={busy}
            title="Replace your edit with a fit of the library's values"
            onClick={() => {
              setBusy(true);
              void callMaterial("material.refit", { material: material.id, properties: [node.name] })
                .catch((err: unknown) => setError({ text: refusal(err), param: "" }))
                .finally(() => setBusy(false));
            }}
          >
            <RefreshCw size={13} /> Fit from the library
          </Button>
        )}
      </div>
      {applied !== undefined && <Curve material={material.id} method={applied} property={node.name} label={label} stamp={stamp} withLibrary={library} pending={dirty} />}
    </div>
  );
}

/** The stored property's curve, asked for again whenever the material changes. */
function Curve({ material, method, property, label, stamp, withLibrary, pending }: { material: string; method: MaterialMethod; property: string; label: string; stamp: string; withLibrary: boolean; pending: boolean }) {
  const sweeps = sweepsOf(method);
  const [wanted, setWanted] = useState<Sweep>("temperature");
  const sweep = sweeps.includes(wanted) ? wanted : sweeps[0];
  const [data, setData] = useState<Evaluated | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let live = true;
    void curveOf(material, property, sweep, withLibrary)
      .then((found) => {
        if (!live) return;
        setData(found);
        setError("");
      })
      .catch((err: unknown) => {
        if (!live) return;
        setData(null);
        setError(refusal(err));
      });
    return () => {
      live = false;
    };
  }, [material, property, sweep, withLibrary, stamp]);
  return (
    <div className="space-y-1">
      {sweeps.length > 1 && <Segmented label="Plot against" value={sweep} onChange={setWanted} options={sweeps.map((s) => ({ value: s, label: SWEEP_LABELS[s] }))} />}
      {data !== null && data.properties[property] !== undefined && <MaterialPlot data={data} property={property} label={label} />}
      {typeof data?.properties[property]?.data?.rms_rel_err === "number" && (
        <Note tip={data.properties[property].data?.source || "No source was given for the points."}>
          {`${percent(data.properties[property].data?.rms_rel_err ?? 0)} from ${data.properties[property].data?.x.length} measured points, ${percent(data.properties[property].data?.max_rel_err ?? 0)} at worst`}
        </Note>
      )}
      {pending && <Note tip="The curve follows once the change is applied.">Curve of the applied method</Note>}
      <ErrorText text={error} />
    </div>
  );
}

const SEVERITY: Readonly<Record<MaterialFinding["severity"], { dot: string; word: string }>> = {
  error: { dot: "failed", word: "Error" },
  warning: { dot: "warning", word: "Warning" },
  info: { dot: "new", word: "Note" },
};

function Findings({ findings, onOpen }: { findings: readonly MaterialFinding[]; onOpen(property: string): void }) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  if (findings.length === 0) return null;
  const press = async (fix: NonNullable<MaterialFinding["fix"]>) => {
    if (fix.command === undefined) return fix.property === undefined ? undefined : onOpen(fix.property);
    setBusy(true);
    setError("");
    try {
      await callMaterial(fix.command, fix.params ?? {});
    } catch (err) {
      setError(refusal(err));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div data-ws="material-findings">
      <ul className="m-0 list-none space-y-1.5 p-0">
        {findings.map((finding, index) => (
          <li key={`${finding.code}:${finding.property ?? ""}:${index}`} className="flex items-start gap-2 text-[12px]">
            <span className={`dot ${SEVERITY[finding.severity].dot} mt-1 shrink-0`} role="img" aria-label={SEVERITY[finding.severity].word} />
            <span className="min-w-0 flex-1 break-words" title={finding.suggestion ?? undefined}>
              {finding.message}
            </span>
            {finding.fix !== null && (
              <Button className="ws-small shrink-0" disabled={busy} onClick={() => void press(finding.fix!)}>
                {finding.fix.label}
              </Button>
            )}
          </li>
        ))}
      </ul>
      <ErrorText text={error} />
    </div>
  );
}

export default function MaterialEditor({ material, property }: { material: NodeSummary; property?: string }) {
  const schema = useStore((s) => s.nodeTypes.material);
  const pushToast = useStore((s) => s.pushToast);
  const kind = material.params.kind === "solid" ? "solid" : "fluid";
  const nodes = useMemo(() => propertiesOf(material), [material]);
  const stamp = useMemo(() => stampOf(material), [material]);
  const [methods, setMethods] = useState<readonly MaterialMethod[]>([]);
  const [findings, setFindings] = useState<readonly MaterialFinding[]>([]);
  const [open, setOpen] = useState(property ?? "density");
  const [stateErrors, setStateErrors] = useState<Record<string, string>>({});
  const [error, setError] = useState("");
  const [taken, setTaken] = useState(false);

  useEffect(() => setOpen(property ?? "density"), [property, material.id]);
  useEffect(() => {
    let live = true;
    void methodsFor(kind)
      .then((found) => live && setMethods(found))
      .catch((err: unknown) => live && setError(refusal(err)));
    return () => {
      live = false;
    };
  }, [kind]);
  useEffect(() => {
    let live = true;
    void findingsOf(material.id)
      .then((found) => live && setFindings(found))
      .catch(() => live && setFindings([]));
    return () => {
      live = false;
    };
  }, [material.id, stamp]);
  useEffect(() => setTaken(false), [material.id]);

  const node = nodes.find((n) => n.name === open) ?? nodes[0];
  const library = material.params.source === "library";
  const setState = async (name: string, value: unknown) => {
    try {
      await callMaterial("material.set_state", { material: material.id, [name]: value });
      setStateErrors({});
    } catch (err) {
      setStateErrors({ [name]: refusal(err) });
      throw err;
    }
  };
  const act = (work: () => Promise<string>) => async () => {
    setError("");
    try {
      const said = await work();
      if (said !== "") pushToast("ok", said);
    } catch (err) {
      if (err instanceof Error && "code" in err && err.code === "materials.name_taken") setTaken(true);
      else setError(refusal(err));
    }
  };
  const save = (overwrite: boolean) =>
    act(async () => {
      await callMaterial("material.save_to_library", { material: material.id, overwrite });
      setTaken(false);
      return `${material.name} saved to your library`;
    });

  return (
    <div className="space-y-3" data-ws="material-editor">
      <div className="flex flex-wrap gap-1" role="tablist" aria-label="Property">
        {nodes.map((n) => (
          <button key={n.id} type="button" role="tab" aria-selected={n.name === node?.name} className={`btn ws-small no-drag ${n.name === node?.name ? "active" : ""}`} onClick={() => setOpen(n.name)}>
            {PROPERTY_LABELS[n.name]}
          </button>
        ))}
      </div>
      {node !== undefined && methods.length > 0 && <PropertyForm key={node.id} material={material} node={node} methods={methods} stamp={stamp} />}
      <Findings findings={findings} onOpen={setOpen} />
      {schema !== undefined && (
        <details open className="text-[12.5px]" data-ws="material-state">
          <summary className="muted cursor-pointer select-none" title="A run takes every property at the reference temperature; the range is what the checks and plots cover.">
            Reference state
          </summary>
          <div className="mt-1.5">
            <SchemaFields
              key={`${material.id}:state`}
              properties={schema.properties}
              values={material.params}
              displays={material.displays}
              status={material.status}
              onCommit={setState}
              onEdit={() => setStateErrors({})}
              errors={stateErrors}
              include={(name) => (library ? FIT_STATE : STATE).has(name)}
            />
          </div>
        </details>
      )}
      <div className="flex flex-wrap gap-1.5" data-ws="material-actions">
        <Button
          onClick={() =>
            void act(async () => {
              const copy = (await callMaterial("material.duplicate", { material: material.id })) as { name: string };
              return `Copied as ${copy.name}`;
            })()
          }
        >
          <Copy size={13} /> Duplicate
        </Button>
        {taken ? (
          <Button onClick={() => void save(true)()} title="Your library already has a material of this name">
            <Save size={13} /> Replace the saved one
          </Button>
        ) : (
          <Button onClick={() => void save(false)()} title="Keep it for your other projects on this computer">
            <Save size={13} /> Save to my library
          </Button>
        )}
        <Button
          onClick={() =>
            void act(async () => {
              const name = await exportMaterial(material.id);
              return name === "" ? "" : `Exported ${name}`;
            })()
          }
        >
          <Download size={13} /> Export…
        </Button>
      </div>
      <ErrorText text={error} />
    </div>
  );
}
