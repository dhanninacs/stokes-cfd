/**
 * The Analyse block of the Results card: Fluent's Reports and Plots on a finished run, in five tabs (Report, XY
 * plot, Histogram, History, Functions). Every number comes from an API command (`results.*`, `run.monitor*`); the
 * arrangement and the chart geometry are `analyseModel.ts` (pure, tested); this file asks and draws.
 *
 * The surfaces are the run's boundary patches and the slice on screen: a report on "slice" is a report on the cut
 * the user is looking at (its plane is sent with the ask). A saved function can colour the model: its range over
 * every surface is asked with `results.evaluate`, added to the run's field list, and the field route serves its
 * values like any field's.
 *
 * The house text rule: a few words on the control, the sentence in the tooltip.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ChevronsUpDown } from "lucide-react";
import { Button } from "../components/ui";
import { Tooltip } from "../components/Tooltip";
import { chooseField, NO_FIELD } from "../panels/fieldsModel";
import { legendOf } from "../panels/legendModel";
import { curveColour } from "../panels/lineModel";
import MeasuredData, { MeasuredMarks } from "../panels/MeasuredData";
import type { MeasuredTarget } from "../panels/measuredModel";
import { copyTableText } from "../panels/monitorsExport";
import { SCREEN_COLOURS } from "../panels/overlayChart";
import PlotSave from "../panels/PlotSave";
import { histogramCsv, historyCsv, scatterCsv } from "../panels/plotCsv";
import { useMeasured } from "../panels/useMeasured";
import { visibleSlices } from "../panels/sliceModel";
import { planeQuery } from "../state/slicePlane";
import { useStore } from "../state/store";
import { saveText } from "../viewport/plotImage";
import { Chips, Note } from "./controls";
import {
  ANALYSE_TABS,
  MAIN_QUANTITIES,
  XY_AXES,
  defaultSurfaces,
  fieldChoices,
  formatValue,
  functionNameProblem,
  histogramChart,
  historyCaption,
  historyFrom,
  robustRange,
  transientStats,
  monitorLabel,
  monitorSeries,
  rangeWith,
  reportCsv,
  reportTable,
  reportText,
  settled,
  toggleSurface,
  xyChart,
  type AnalyseTab,
  type FieldFunction,
  type HistogramReply,
  type IntegralsReply,
  type SurfacePlotReply,
  type SurfacesReply,
} from "./analyseModel";
import { historyAxis } from "./timeModel";
import { followingReport, historyNotes, varyingInTree } from "../panels/timeProfileModel";
import { useVariables } from "../panels/variablesControl";
import { prettyUnits } from "../panels/variablesModel";
import "./linePlot.css";
import "./analyse.css";

const WIDTH = 300;
const HEIGHT = 150;

/** Series colours after the first (which follows the colour map's curve colour): theme tokens. */
const SERIES = ["var(--warn)", "var(--danger)", "var(--text-muted)", "var(--accent)"];

type Ask = <T>(method: string, params: Record<string, unknown>) => Promise<T>;

function useAsk(): Ask | null {
  const client = useStore((s) => s.client);
  return useMemo(() => (client === null ? null : <T,>(method: string, params: Record<string, unknown>) => client.call<T>(method, params)), [client]);
}

/** The plane of the first slice on screen, as the results commands take it; undefined for the run's own. */
function useSlicePlane(): string | undefined {
  const slices = useStore((s) => s.slices);
  return useMemo(() => {
    // A slice of the list is a plane of its own; with none, "slice" is the run's mid-plane cut.
    const shown = visibleSlices(slices)[0];
    return shown === undefined ? undefined : (planeQuery(shown.plane) ?? undefined);
  }, [slices]);
}

function message(error: unknown): string {
  if (error instanceof Error) return error.message;
  if (typeof error === "object" && error !== null && "message" in error) return String((error as { message: unknown }).message);
  return String(error);
}

function Select({ label, value, options, onChange, ws }: { label: string; value: string; options: readonly { value: string; label: string }[]; onChange: (v: string) => void; ws: string }) {
  return (
    <div className="select-wrap analyse-select">
      <select className="field" aria-label={label} value={value} onChange={(e) => onChange(e.target.value)} data-ws={ws}>
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
      <ChevronsUpDown size={12} className="select-chevron" aria-hidden="true" />
    </div>
  );
}

function Axes({ chart, xLabel }: { chart: { x0: number; x1: number; y0: number; y1: number; xTicks: { value: number; at: number; label: string }[]; yTicks: { value: number; at: number; label: string }[] }; xLabel: string }) {
  return (
    <>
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
        {xLabel}
      </text>
    </>
  );
}

function Legend({ names, colours }: { names: readonly string[]; colours: readonly string[] }) {
  if (names.length < 2) return null;
  return (
    <div className="analyse-legend">
      {names.map((n, i) => (
        <span key={n}>
          <i style={{ background: colours[i] }} />
          {n}
        </span>
      ))}
    </div>
  );
}

export default function AnalyseBlock() {
  const ask = useAsk();
  const run = useStore((s) => s.results.data?.run ?? null);
  const shownField = useStore((s) => s.results.view.field);
  // Two primitives, not `legendOf(...)`: a selector that builds an object re-renders forever.
  const map = useStore((s) => legendOf(s.results.view).map);
  const reverse = useStore((s) => legendOf(s.results.view).reverse);
  const plane = useSlicePlane();
  const [tab, setTab] = useState<AnalyseTab | null>(null);
  const [info, setInfo] = useState<SurfacesReply | null>(null);
  const [chosen, setChosen] = useState<string[]>([]);
  const [field, setField] = useState<string>("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [report, setReport] = useState<IntegralsReply | null>(null);
  const [allRows, setAllRows] = useState(false);
  const [plot, setPlot] = useState<SurfacePlotReply | null>(null);
  const [axis, setAxis] = useState("radius");
  const [hist, setHist] = useState<HistogramReply | null>(null);
  const [bins, setBins] = useState("20");
  // Values that vary in time (ADR-0022 addendum 2026-11-24): the history says which report follows each.
  const treeNow = useStore((s) => s.tree);
  const varying = useMemo(() => varyingInTree(treeNow), [treeNow]);
  const [history, setHistory] = useState<{ name: string; label: string; units: string; x: number[]; y: number[] }[] | null>(null);
  const [historyPick, setHistoryPick] = useState(0);
  // The history's view (ADR-0022 addendum 2026-11-24): the robust range by default or the full one, and where it starts.
  const [historyFull, setHistoryFull] = useState(false);
  const [fromText, setFromText] = useState("");
  const [fromDraft, setFromDraft] = useState<string | null>(null);
  const [fromError, setFromError] = useState("");
  // The shortest period of a profile, for a transient history's last-period mean (the server's `solve.write_suggestion`).
  const [period, setPeriod] = useState<number | null>(null);
  const [fnName, setFnName] = useState("");
  const [fnText, setFnText] = useState("");
  const [fnNote, setFnNote] = useState("");

  const colours = useMemo(() => [curveColour(map, reverse), ...SERIES], [map, reverse]);
  const plotBox = useRef<HTMLDivElement>(null);
  const pushToast = useStore((s) => s.pushToast);

  // Measured data belongs to the plot on screen: a field against a coordinate, or one report's history.
  const shownHistory = tab === "history" && history !== null ? (history[Math.min(historyPick, history.length - 1)] ?? null) : null;
  const measuredTarget = useMemo<MeasuredTarget | null>(() => {
    if (tab === "xy" && plot !== null) return { plot: "xy", field: plot.field, axis: plot.axis, units: plot.units };
    if (shownHistory !== null) return { plot: "history", field: shownHistory.name, axis: "", units: shownHistory.units };
    return null;
  }, [tab, plot, shownHistory]);
  // A surface's points are a cloud, not a curve: only a history has a difference to give.
  const measured = useMeasured(measuredTarget, shownHistory);

  const loadInfo = useCallback(async () => {
    if (ask === null || run === null) return;
    try {
      const reply = await ask<SurfacesReply>("results.surfaces", { run });
      setInfo(reply);
      setChosen((before) => (before.length > 0 && before.every((id) => reply.surfaces.some((s) => s.id === id)) ? before : defaultSurfaces(reply.surfaces)));
      setError("");
    } catch (e) {
      setError(message(e));
    }
  }, [ask, run]);

  // The surfaces and fields are asked when the block opens, and again for a new run.
  useEffect(() => {
    if (tab !== null) void loadInfo();
  }, [tab, loadInfo]);

  // The field follows the one colouring the model until the user picks another here.
  useEffect(() => {
    if (field === "" && shownField !== NO_FIELD) setField(shownField);
  }, [field, shownField]);

  // Every variable the run can show (stored, derived and the user's functions), from the catalogue; the
  // surfaces' own list until the catalogue has answered.
  const catalogue = useVariables((s) => s.reply?.variables ?? null);
  const fields = useMemo(() => {
    if (catalogue !== null) return catalogue.filter((v) => v.available).map((v) => ({ value: v.name, label: `${v.label}${v.units ? ` (${prettyUnits(v.units)})` : ""}` }));
    return info === null ? [] : fieldChoices(info.fields, info.functions);
  }, [catalogue, info]);
  const fieldValue = fields.some((f) => f.value === field) ? field : (fields[0]?.value ?? "");

  const common = useCallback(
    (surfaces: string[]) => ({ run, surfaces, field: fieldValue, ...(plane !== undefined && surfaces.includes("slice") ? { plane } : {}) }),
    [run, fieldValue, plane],
  );

  const go = async (work: () => Promise<void>) => {
    setBusy(true);
    setError("");
    try {
      await work();
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  };

  const compute = () => {
    if (ask === null || tab === null) return;
    if (tab === "report") void go(async () => setReport(await ask<IntegralsReply>("results.surface_integrals", common(chosen))));
    if (tab === "xy") void go(async () => setPlot(await ask<SurfacePlotReply>("results.surface_plot", { ...common(chosen), axis })));
    if (tab === "histogram") void go(async () => setHist(await ask<HistogramReply>("results.histogram", { ...common(chosen), bins: Number(bins) })));
    if (tab === "history")
      void go(async () => {
        const listed = await ask<{ monitors: { name: string; sign?: number; opening?: string; label?: string; unit?: string }[] }>("run.monitors", { run });
        const tables = await Promise.all(
          listed.monitors.map(async (m) => {
            const table = await ask<{ columns: string[]; values: Record<string, number[]>; units?: Record<string, string> }>("run.monitor", { run, name: m.name });
            // The server's sign turns an inlet's flow rate (the solver's: out of the domain) into the flow in.
            const series = monitorSeries(table, m.sign === -1 ? -1 : 1);
            if (series === null) return null;
            // The user's own monitor comes with its label and unit; a pressure the server turned into Pa says so
            // in the table's own units.
            const named = m.label !== undefined ? { label: m.label, units: m.unit ?? "" } : monitorLabel(m.name, m.opening ?? "");
            return { name: m.name, label: named.label, units: table.units?.[series.column] ?? named.units, x: series.x, y: series.y };
          }),
        );
        try {
          const said = await ask<{ period: number | null }>("solve.write_suggestion", {});
          setPeriod(typeof said.period === "number" && said.period > 0 ? said.period : null);
        } catch {
          setPeriod(null);
        }
        const found = tables.filter((t): t is NonNullable<typeof t> => t !== null);
        setHistory(found);
        // A value that varies in time opens the history on the report that follows it (ADR-0022 addendum 16).
        if (varying.length > 0) setHistoryPick(followingReport(found.map((t) => t.name), varying));
      });
  };

  // A tab answers as soon as it opens, and again whenever its surfaces, field, axis, bins or the slice
  // change (a moment after the last change), so what is on screen is never an answer to an older question
  // and an error from an earlier choice does not stay after the choice has changed.
  useEffect(() => {
    if (info === null || tab === null || tab === "functions" || chosen.length === 0) return;
    if (tab === "history" && history !== null) return;
    const timer = window.setTimeout(compute, 250);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [info, tab, chosen, fieldValue, axis, bins, plane]);

  const saveFunction = () => {
    if (ask === null) return;
    const problem = functionNameProblem(fnName);
    if (problem !== null) {
      setFnNote(problem);
      return;
    }
    void go(async () => {
      const surface = info?.surfaces[0]?.id ?? "slice";
      const checked = await ask<{ units: string; min: number | null; max: number | null }>("results.evaluate", { run, surface, field: fnText });
      await ask("results.function_save", { name: fnName.trim(), definition: fnText.trim() });
      setFnNote(`${fnName.trim()} saved: ${formatValue(checked.min)} to ${formatValue(checked.max)} ${checked.units} on ${info?.surfaces[0]?.name ?? "the slice"}`);
      setFnName("");
      setFnText("");
      await loadInfo();
    });
  };

  const removeFunction = (fn: FieldFunction) => {
    if (ask === null) return;
    void go(async () => {
      await ask("results.function_remove", { function: fn.id ?? fn.name });
      await loadInfo();
    });
  };

  /** Colour the model by a function: its range over every surface, added to the run's fields, then chosen. */
  const colourBy = (fn: FieldFunction) => {
    if (ask === null || info === null) return;
    void go(async () => {
      let min = Infinity;
      let max = -Infinity;
      let units = "";
      for (const s of info.surfaces) {
        const r = await ask<{ units: string; min: number | null; max: number | null }>("results.evaluate", { run, surface: s.id, field: fn.name, ...(s.kind === "slice" && plane !== undefined ? { plane } : {}) });
        units = r.units;
        if (r.min !== null) min = Math.min(min, r.min);
        if (r.max !== null) max = Math.max(max, r.max);
      }
      if (!(max >= min)) throw new Error(`${fn.name} has no finite value on the model`);
      useStore.setState((st) => {
        const data = st.results.data;
        if (data === null) return st;
        const fieldsNext = [...data.fields.filter((f) => f.name !== fn.name), { name: fn.name, units, min, max }];
        const live = { ...st.results, data: { ...data, fields: fieldsNext } };
        return { results: chooseField(live, fn.name) };
      });
    });
  };

  if (run === null) return null;

  const surfaceChips = (multi: boolean) =>
    info === null ? null : (
      <div className="guided-chips wide analyse-surfaces" role="group" aria-label="Surfaces">
        {info.surfaces.map((s) => (
          <button
            key={s.id}
            type="button"
            className="guided-chip no-drag"
            aria-pressed={chosen.includes(s.id)}
            title={`${s.name}: ${formatValue(s.area)} m2, ${s.triangles} triangles`}
            data-choice={s.id}
            onClick={() => setChosen(multi ? toggleSurface(chosen, s.id) : [s.id])}
          >
            <span>{s.kind === "slice" ? "Slice" : s.name}</span>
          </button>
        ))}
      </div>
    );

  const fieldRow = (
    <div className="looks-row">
      <span className="looks-label">Field</span>
      <Select label="Field" value={fieldValue} options={fields} onChange={setField} ws="analyse-field" />
    </div>
  );

  // The answer follows the choices by itself; this says when it is on its way.
  const computeButton = busy ? <Note tip="The server is computing the answer for these surfaces and this field">Computing…</Note> : null;

  return (
    <div className="analyse" data-ws="guided-analyse">
      <div className="analyse-head muted">Analyse</div>
      <div className="looks-row">
        <div className="guided-chips wide analyse-tabs" role="group" aria-label="Analyse">
          {ANALYSE_TABS.map((t) => (
            <Tooltip key={t.id} label={t.tip} side="top">
              <button type="button" className="guided-chip no-drag" aria-pressed={tab === t.id} data-choice={t.id} data-ws={`analyse-tab-${t.id}`} onClick={() => setTab(tab === t.id ? null : t.id)}>
                <span>{t.label}</span>
              </button>
            </Tooltip>
          ))}
        </div>
      </div>

      {tab !== null && info === null && error === "" && <Note>Reading the surfaces…</Note>}

      {tab === "report" && info !== null && (
        <>
          {surfaceChips(true)}
          {fieldRow}
          {computeButton}
          {report !== null && (() => {
            const table = reportTable(report, allRows ? null : MAIN_QUANTITIES);
            return (
              <div className="analyse-table-wrap" data-ws="analyse-report">
                <table className="analyse-table">
                  <thead>
                    <tr>
                      <th>{report.field === "" ? "" : `${report.field}${report.field_units ? ` (${report.field_units})` : ""}`}</th>
                      {table.columns.map((c) => (
                        <th key={c}>{c === "slice" ? "Slice" : c}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {table.rows.map((r) => (
                      <tr key={r.key}>
                        <th title={r.units === "" ? r.label : `${r.label} (${r.units})`}>
                          {r.short}
                          {r.units !== "" && <span className="analyse-unit muted">{r.units}</span>}
                        </th>
                        {r.cells.map((c, i) => (
                          <td key={i}>{c}</td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            );
          })()}
          {report !== null && (
            <div className="guided-actions">
              <Tooltip label={allRows ? "Only the main rows" : "Every quantity: facet and vertex values, the integral, the mass-weighted uniformity"} side="top">
                <Button onClick={() => setAllRows(!allRows)} data-ws="analyse-all-rows">
                  {allRows ? "Fewer" : "All rows"}
                </Button>
              </Tooltip>
              <Tooltip label="Copy the whole report to the clipboard, tab separated, for a spreadsheet" side="top">
                <Button onClick={() => void copyTableText(reportText(report)).then((ok) => pushToast(ok ? "ok" : "error", ok ? "Report copied" : "The report could not be copied"))} data-ws="analyse-report-copy">
                  Copy
                </Button>
              </Tooltip>
              <Tooltip label="Save the whole report, at full precision, as a CSV file" side="top">
                <Button onClick={() => void saveText(reportCsv(report), `${run}-report-${report.field || "flow"}.csv`, "Save the report")} data-ws="analyse-report-csv">
                  CSV
                </Button>
              </Tooltip>
              {report.density !== null && <Note tip="The fluid material's density at its reference temperature, used for mass flow and mass weighting">{`ρ ${formatValue(report.density)} kg/m3`}</Note>}
            </div>
          )}
        </>
      )}

      {tab === "xy" && info !== null && (
        <>
          {surfaceChips(true)}
          {fieldRow}
          <Tooltip label="Radius is the distance from each surface's own axis: its centre, along its normal" side="top" describe={false}>
            <div className="looks-row">
              <span className="looks-label">Against</span>
              <Chips<string> label="Against" value={axis} choices={XY_AXES} onChange={setAxis} wide />
            </div>
          </Tooltip>
          {computeButton}
          {plot !== null && (() => {
            // The measured points share the axes, so they are on the chart even past the surface's own.
            const all = xyChart([...plot.series, ...measured.sets], WIDTH, HEIGHT, plot.x_units, "dots");
            const chart = { ...all, paths: all.paths.slice(0, plot.series.length) };
            const title = `${plot.field}${plot.units ? ` (${plot.units})` : ""} against ${plot.axis === "radius" ? "radius" : plot.axis}`;
            return (
              <>
              <div className="line-plot" data-ws="analyse-xy" ref={plotBox}>
                <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label={title}>
                  <Axes chart={chart} xLabel={`${plot.axis === "radius" ? "r" : plot.axis} (${chart.xUnit})`} />
                  {chart.paths.map((d, i) => (
                    <path key={i} className="analyse-dots" d={d} style={{ stroke: colours[i % colours.length] }} />
                  ))}
                  <MeasuredMarks points={measured.sets.map((m) => m.x.map((x, k) => chart.place(x, m.y[k] ?? Number.NaN)))} />
                </svg>
                <Legend names={plot.series.map((s) => (s.surface === "slice" ? "Slice" : s.surface))} colours={colours} />
                <div className="line-title muted">{title}</div>
              </div>
              {measuredTarget !== null && <MeasuredData target={measuredTarget} measured={measured} ws="xy-measured" />}
              <PlotSave
                plot={plotBox}
                name={`${run}-${plot.field}-against-${plot.axis}`}
                title={title}
                legend={[...plot.series.map((s, i) => ({ name: s.surface, colour: colours[i % colours.length]! })), ...measured.sets.map((m, i) => ({ name: m.name, colour: SCREEN_COLOURS[i % SCREEN_COLOURS.length]! }))]}
                csv={() => scatterCsv(plot)}
                ws="analyse-xy-save"
              />
              </>
            );
          })()}
        </>
      )}

      {tab === "histogram" && info !== null && (
        <>
          {surfaceChips(true)}
          {fieldRow}
          <div className="looks-row">
            <span className="looks-label">Bins</span>
            <Chips<string> label="Bins" value={bins} choices={["10", "20", "40"].map((b) => ({ value: b, label: b }))} onChange={setBins} wide />
          </div>
          {computeButton}
          {hist !== null && (() => {
            const chart = histogramChart(hist, WIDTH, HEIGHT);
            const title = `${hist.field}${hist.units ? ` (${hist.units})` : ""}: share of ${formatValue(hist.total)} m2`;
            return (
              <>
              <div className="line-plot" data-ws="analyse-histogram" ref={plotBox}>
                <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label={title}>
                  <Axes chart={chart} xLabel={hist.units || hist.field} />
                  {chart.bars.map((b, i) => (
                    <rect key={i} className="analyse-bar" x={b.x} y={b.y} width={b.w} height={b.h} style={{ fill: colours[0] }}>
                      <title>{b.label}</title>
                    </rect>
                  ))}
                  <text className="line-tick" x={chart.x0 + 2} y={chart.y0 + 8}>
                    % area
                  </text>
                </svg>
                <div className="line-title muted">{title}</div>
              </div>
              <PlotSave plot={plotBox} name={`${run}-${hist.field}-histogram`} title={title} csv={() => histogramCsv(hist)} ws="analyse-histogram-save" />
              </>
            );
          })()}
        </>
      )}

      {tab === "history" && (
        <>
          {history === null && busy && <Note>Reading the solver's reports…</Note>}
          {history !== null && history.length === 0 && <Note tip="The run wrote no report files">No reports</Note>}
          {history !== null && history.length > 0 && (() => {
            const pick = Math.min(historyPick, history.length - 1);
            const h = history[pick]!;
            const timed = historyAxis(h.x) !== "iteration";
            const fromRead = historyFrom(fromText, h.x);
            const from = "from" in fromRead ? fromRead.from : undefined;
            // A robust range by default: the start-up spike is drawn at the edge and marked, not left to flatten the rest.
            const robust = robustRange(h.x, h.y, from);
            const chart = xyChart([{ x: h.x, y: h.y }, ...measured.sets], WIDTH, HEIGHT, "", "line", { ...(robust !== null && !historyFull ? { yRange: rangeWith(robust.range, measured.sets) } : {}), ...(from !== undefined ? { xFrom: from } : {}) });
            const end = timed ? null : settled(from === undefined ? h.y : h.y.filter((_, i) => h.x[i]! >= from));
            // The numbers under the plot describe what it draws: past the start-up while the robust range leaves it out.
            const skipStart = from === undefined && robust !== null && !historyFull;
            const stats = timed ? transientStats(h.x, h.y, skipStart ? robust.after : from, period) : null;
            const unitText = h.units !== "" ? ` ${h.units}` : "";
            const commitFrom = () => {
              const text = fromDraft;
              if (text === null) return;
              const read = historyFrom(text, h.x);
              if ("error" in read) {
                setFromError(read.error);
                return;
              }
              setFromError("");
              setFromText(text.trim());
              setFromDraft(null);
            };
            return (
              <>
                <div className="looks-row">
                  <span className="looks-label">Report</span>
                  <Select label="Report" value={String(pick)} options={history.map((m, i) => ({ value: String(i), label: m.label }))} onChange={(v) => setHistoryPick(Number(v))} ws="analyse-history-pick" />
                </div>
                <div className="looks-row analyse-history-view">
                  <span className="looks-label">Range</span>
                  <Tooltip label={robust === null ? "Every value is in view" : "Robust leaves out the start-up spike and marks it at the edge; Full draws every value"} side="top" describe={false}>
                    <div>
                      <Chips<string>
                        label="History range"
                        value={historyFull || robust === null ? "full" : "robust"}
                        choices={[
                          { value: "robust", label: "Robust", ...(robust === null ? { disabled: "Every value is in view" } : {}) },
                          { value: "full", label: "Full" },
                        ]}
                        onChange={(v) => setHistoryFull(v === "full")}
                      />
                    </div>
                  </Tooltip>
                  <Tooltip label={`Leave out the start: draw the history from this ${timed ? "time (s)" : "iteration"} on; empty for the whole run`} side="top" describe={false}>
                    <label className="analyse-from">
                      <span className="muted">from {timed ? "t =" : "it"}</span>
                      <input
                        className="field mono"
                        inputMode="decimal"
                        aria-label={`Draw the history from this ${timed ? "time" : "iteration"}`}
                        aria-invalid={fromError !== "" || undefined}
                        placeholder="start"
                        value={fromDraft ?? fromText}
                        onChange={(e) => {
                          setFromDraft(e.target.value);
                          setFromError("");
                        }}
                        onBlur={commitFrom}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") commitFrom();
                          if (e.key === "Escape") {
                            setFromDraft(null);
                            setFromError("");
                          }
                        }}
                        data-ws="analyse-history-from"
                      />
                    </label>
                  </Tooltip>
                </div>
                {fromError !== "" && (
                  <p role="alert" className="guided-error" data-ws="analyse-history-from-error">
                    {fromError}
                  </p>
                )}
                <div className="line-plot" data-ws="analyse-history" ref={plotBox}>
                  <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label={h.label}>
                    <defs>
                      <clipPath id="analyse-history-clip">
                        <rect x={chart.x0} y={chart.y0 - 1} width={chart.x1 - chart.x0} height={chart.y1 - chart.y0 + 2} />
                      </clipPath>
                    </defs>
                    <Axes chart={chart} xLabel={historyAxis(h.x)} />
                    <path className="line-curve" d={chart.paths[0]} style={{ stroke: colours[0] }} clipPath="url(#analyse-history-clip)" />
                    <MeasuredMarks points={measured.sets.map((m) => m.x.map((x, k) => chart.place(x, m.y[k] ?? Number.NaN)))} />
                    {chart.clipped.map((c, i) => (
                      <path key={i} className="analyse-clip-mark" d={c.edge === "top" ? `M${c.x - 4} ${c.y + 6}L${c.x} ${c.y}L${c.x + 4} ${c.y + 6}Z` : `M${c.x - 4} ${c.y - 6}L${c.x} ${c.y}L${c.x + 4} ${c.y - 6}Z`} data-ws="analyse-history-clipped">
                        <title>{`Off the range: ${formatValue(c.value)}${unitText}`}</title>
                      </path>
                    ))}
                  </svg>
                  {chart.clipped.length > 0 && (
                    <Note tip="The robust range leaves out the start-up of the run; Full draws every value" data-ws="analyse-history-clip-note">
                      {`Start-up to ${formatValue(chart.clipped.reduce((a, c) => (Math.abs(c.value) > Math.abs(a) ? c.value : a), chart.clipped[0]!.value))}${unitText} off the range`}
                    </Note>
                  )}
                  {historyNotes(history.map((m) => m.name), varying).map((note) => (
                    <Note key={note.text} tip={note.tip} data-ws="analyse-history-varies">
                      {note.text}
                    </Note>
                  ))}
                  {/* Wrapped, not cut: a transient caption's max and period mean are past the width of the card. */}
                  <div className="line-title line-caption muted" data-ws="analyse-history-caption">
                    {historyCaption(h.label, h.units, end, stats, skipStart)}
                  </div>
                </div>
                {measuredTarget !== null && <MeasuredData target={measuredTarget} measured={measured} ws="history-measured" />}
                <PlotSave
                  plot={plotBox}
                  name={`${run}-${h.label}-history`}
                  title={h.units === "" ? h.label : `${h.label} (${h.units})`}
                  legend={measured.sets.length === 0 ? undefined : [{ name: "Computed", colour: colours[0]! }, ...measured.sets.map((m, i) => ({ name: m.name, colour: SCREEN_COLOURS[i % SCREEN_COLOURS.length]! }))]}
                  csv={() => historyCsv(h, historyAxis(h.x))}
                  ws="analyse-history-save"
                />
              </>
            );
          })()}
        </>
      )}

      {tab === "functions" && info !== null && (
        <>
          {info.functions.length === 0 && <Note tip="A function is a name for an expression, e.g. p_total = p + 0.5 * U_mag^2. It reports, plots and colours like a field.">No functions yet</Note>}
          {info.functions.map((fn) => (
            <div key={fn.name} className="analyse-function">
              <span className="mono" title={fn.definition}>
                {fn.name} = {fn.definition}
              </span>
              <Tooltip label="Colour the model by this function" side="top">
                <Button onClick={() => colourBy(fn)} data-ws={`analyse-colour-${fn.name}`}>
                  Colour
                </Button>
              </Tooltip>
              <Tooltip label="Remove this function (Undo brings it back)" side="top">
                <Button onClick={() => removeFunction(fn)} data-ws={`analyse-remove-${fn.name}`}>
                  Remove
                </Button>
              </Tooltip>
            </div>
          ))}
          <div className="analyse-new-function">
            <input className="field mono" aria-label="Function name" placeholder="name" value={fnName} spellCheck={false} onChange={(e) => setFnName(e.target.value)} data-ws="analyse-fn-name" />
            <span>=</span>
            <input className="field mono" aria-label="Function definition" placeholder="p + 0.5 * U_mag^2" value={fnText} spellCheck={false} onChange={(e) => setFnText(e.target.value)} onKeyDown={(e) => e.key === "Enter" && saveFunction()} data-ws="analyse-fn-text" />
          </div>
          <div className="guided-actions">
            <Tooltip label="Check the expression on the model, then save it with the project" side="top">
              <Button onClick={saveFunction} aria-disabled={busy || fnText.trim() === "" || undefined} data-ws="analyse-fn-save">
                Save
              </Button>
            </Tooltip>
          </div>
          <Note tip="Names: the run's fields (U_mag, p...), components U_x U_y U_z, coordinates x y z, rho, pi. Functions: sqrt abs min max clamp sin cos tan exp log log10. Units in brackets: 2 [m/s].">
            {fnNote !== "" ? fnNote : "Fields, U_x, x, rho; units in [ ]"}
          </Note>
        </>
      )}

      {error !== "" && (
        <p role="alert" className="guided-error" data-ws="analyse-error">
          {error}
        </p>
      )}
    </div>
  );
}
