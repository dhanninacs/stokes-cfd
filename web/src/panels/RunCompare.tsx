/**
 * Two runs compared: their numbers in a table (pressure drop, flows, temperatures, time) with the change from the
 * first, and their residual and monitor curves on one chart. Full mode's Results panel shows all of it; the Guided
 * card the `compact` form, the table and the residuals.
 *
 * Read-only: choosing a run here changes neither what is on screen nor the model.
 */
import { useEffect, useMemo, useState } from "react";
import { ChevronsUpDown, Columns2 } from "lucide-react";
import { openSideBySide } from "../compare/SideBySide";
import { Note } from "../components/Note";
import { Button } from "../components/ui";
import { monitorLabel, monitorSeries, xyChart } from "../guided/analyseModel";
import { historyAxis } from "../guided/timeModel";
import { useStore } from "../state/store";
import type { ResidualSeries } from "../state/residualSeries";
import { residualLabel } from "../state/residualSeries";
import { prettyUnit } from "../util/units";
import ResidualPlot from "./ResidualPlot";
import { residualsLoading } from "./runApi";
import { comparableRuns, defaultPair, overlay, readCompare, runOption, seriesOf, sharedFields, sharedMonitors, type CompareRow } from "./runCompareModel";
import "../guided/linePlot.css";
import "./runPanel.css";

const WIDTH = 320;
const HEIGHT = 170;

interface Monitor {
  name: string;
  opening: string;
  sign: 1 | -1;
}
interface Curve {
  x: number[];
  y: number[];
}

function Pick({ label, value, options, onChange, ws }: { label: string; value: string; options: readonly { value: string; label: string }[]; onChange: (value: string) => void; ws: string }) {
  return (
    <label className="guided-field">
      <span>{label}</span>
      <div className="select-wrap">
        <select className="field" aria-label={label} value={value} onChange={(e) => onChange(e.target.value)} data-ws={ws}>
          {options.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
        <ChevronsUpDown size={13} className="select-chevron" aria-hidden="true" />
      </div>
    </label>
  );
}

/** One monitor of both runs: the first run solid in the first series colour, the second in the second. */
function MonitorOverlay({ curves, unit, names }: { curves: readonly [Curve, Curve]; unit: string; names: readonly [string, string] }) {
  const chart = xyChart(curves, WIDTH, HEIGHT, "", "line");
  return (
    <div className="line-plot" data-ws="compare-monitor-plot">
      <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label={`${names[0]} and ${names[1]}`}>
        {chart.yTicks.map((t) => (
          <g key={`y${t.value}`}>
            <line className="line-grid" x1={chart.x0} x2={chart.x1} y1={t.at} y2={t.at} />
            <text className="line-tick" x={chart.x0 - 4} y={t.at + 3.5} textAnchor="end">
              {t.label}
            </text>
          </g>
        ))}
        <line className="line-axis" x1={chart.x0} x2={chart.x1} y1={chart.y1} y2={chart.y1} />
        {chart.xTicks.map((t) => (
          <text key={`x${t.value}`} className="line-tick" x={t.at} y={chart.y1 + 12} textAnchor="middle">
            {t.label}
          </text>
        ))}
        <text className="line-tick" x={chart.x1} y={HEIGHT - 3} textAnchor="end">
          {historyAxis(curves[0].x)}
        </text>
        {chart.paths.map((d, i) => (
          <path key={i} className={`res-line s${i}`} d={d} />
        ))}
      </svg>
      <ul className="run-legend" aria-label="Runs">
        {names.map((name, i) => (
          <li key={i}>
            <span className={`run-swatch s${i}`} aria-hidden="true" /> {name}
          </li>
        ))}
        {unit !== "" && <li className="muted">{unit}</li>}
      </ul>
    </div>
  );
}

export default function RunCompare({ compact = false }: { compact?: boolean }) {
  const execute = useStore((s) => s.execute);
  const all = useStore((s) => s.run.runs);
  const shown = useStore((s) => s.results.run);
  const runs = useMemo(() => comparableRuns(all), [all]);
  const [chosen, setChosen] = useState<{ a: string | null; b: string | null }>({ a: null, b: null });
  const pair = useMemo(() => defaultPair(runs, shown), [runs, shown]);
  const has = (id: string | null) => id !== null && runs.some((r) => r.id === id);
  const b = has(chosen.b) ? chosen.b : (pair?.[1] ?? null);
  const a = has(chosen.a) ? chosen.a : (pair?.[0] ?? null);
  const same = a !== null && a === b;

  const [rows, setRows] = useState<CompareRow[]>([]);
  const [series, setSeries] = useState<[ResidualSeries, ResidualSeries] | null>(null);
  const [field, setField] = useState("");
  const [monitors, setMonitors] = useState<Monitor[]>([]);
  const [monitor, setMonitor] = useState("");
  const [curves, setCurves] = useState<{ pair: [Curve, Curve]; unit: string } | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    setRows([]);
    setSeries(null);
    setMonitors([]);
    setError("");
    if (a === null || b === null || a === b) return;
    let live = true;
    const ask = (name: string, params: Record<string, unknown>) => execute(name, params, { silent: true });
    ask("run.compare", { runs: [a, b] })
      .then((raw) => live && setRows(readCompare(raw)))
      .catch((err: unknown) => live && setError(err instanceof Error ? err.message : String(err)));
    // A reopened run's history comes back from its host: asked again until both are in, for a minute at most.
    let timer = 0;
    let tries = 0;
    const histories = () => {
      Promise.all([ask("run.residuals", { run: a }), ask("run.residuals", { run: b })])
        .then(([x, y]) => {
          if (!live) return;
          setSeries([seriesOf(x), seriesOf(y)]);
          if ((residualsLoading(x) || residualsLoading(y)) && tries++ < 30) timer = window.setTimeout(histories, 2000);
        })
        .catch(() => undefined);
    };
    histories();
    if (!compact) {
      Promise.all([ask("run.monitors", { run: a }), ask("run.monitors", { run: b })])
        .then(([x, y]) => live && setMonitors(sharedMonitors(x, y)))
        .catch(() => undefined); // the host is gone: the table still stands
    }
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [a, b, compact, execute]);

  const picked = monitors.find((m) => m.name === monitor) ?? monitors[0] ?? null;
  useEffect(() => {
    setCurves(null);
    if (picked === null || a === null || b === null) return;
    let live = true;
    const ask = (run: string) => execute("run.monitor", { run, name: picked.name }, { silent: true }) as Promise<{ columns: string[]; values: Record<string, number[]>; units?: Record<string, string> }>;
    Promise.all([ask(a), ask(b)])
      .then(([x, y]) => {
        const one = monitorSeries(x, picked.sign);
        const two = monitorSeries(y, picked.sign);
        if (!live || one === null || two === null) return;
        const [ux, uy] = [x.units?.[one.column] ?? "", y.units?.[two.column] ?? ""];
        // One in pascals and one kinematic are not one axis.
        if (ux === uy) setCurves({ pair: [one, two], unit: ux !== "" ? ux : monitorLabel(picked.name, picked.opening).units });
      })
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [picked, a, b, execute]);

  if (pair === null) {
    return <Note tip="Run the case again after a change: the two results can then be set side by side.">Finish two runs to compare them</Note>;
  }
  const nameOf = (id: string | null) => {
    const run = runs.find((r) => r.id === id);
    return run === undefined ? "" : run.name !== "" ? run.name : run.id;
  };
  const names: [string, string] = [nameOf(a), nameOf(b)];
  const options = runs.map((r) => ({ value: r.id, label: runOption(r) }));
  const fields = series === null ? [] : sharedFields(series[0], series[1]);
  const drawn = fields.includes(field) ? field : (fields[0] ?? "");
  return (
    <div className="run-compare" data-ws="run-compare">
      <Pick label="Run A" value={a ?? ""} options={options} onChange={(id) => setChosen({ a: id, b })} ws="compare-a" />
      <Pick label="Run B" value={b ?? ""} options={options} onChange={(id) => setChosen({ a, b: id })} ws="compare-b" />
      {same && <Note tip="Both menus name the same run.">Choose two different runs</Note>}
      {!same && a !== null && b !== null && (
        <Button title="Both flows cut at one place, moved together" onClick={() => openSideBySide([a, b])} data-ws="compare-side-by-side">
          <Columns2 size={13} aria-hidden="true" /> See side by side
        </Button>
      )}
      {error !== "" && (
        <p role="alert" className="mesh-error">
          {error}
        </p>
      )}
      {rows.length > 0 && (
        <div className="run-compare-scroll">
          <table className="mesh-quality" aria-label="The two runs' results" data-ws="compare-table">
            <thead>
              <tr>
                <th scope="col" className="muted">
                  Result
                </th>
                <th scope="col" className="muted" title={names[0]}>
                  A
                </th>
                <th scope="col" className="muted" title={names[1]}>
                  B
                </th>
                <th scope="col" className="muted" title="From run A to run B">
                  Change
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.key}>
                  <th scope="row">
                    {r.label}
                    {r.unit !== "" && <span className="muted"> ({r.unit})</span>}
                  </th>
                  <td className="mesh-q-value">{r.values[0]}</td>
                  <td className="mesh-q-value">{r.values[1]}</td>
                  <td className="muted">{r.change}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {series !== null && drawn !== "" && (
        <>
          <Pick label="Residual" value={drawn} options={fields.map((f) => ({ value: f, label: residualLabel(f) }))} onChange={setField} ws="compare-field" />
          <ResidualPlot series={overlay(series[0], series[1], drawn, names)} target={null} />
        </>
      )}
      {!compact && picked !== null && (
        <>
          <Pick label="Monitor" value={picked.name} options={monitors.map((m) => ({ value: m.name, label: monitorLabel(m.name, m.opening).label }))} onChange={setMonitor} ws="compare-monitor" />
          {curves !== null && <MonitorOverlay curves={curves.pair} unit={prettyUnit(curves.unit)} names={names} />}
        </>
      )}
    </div>
  );
}
