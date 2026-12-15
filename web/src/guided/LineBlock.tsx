/**
 * The plot over a line and the profile from a wall, on the Guided Results card and the Full mode Results panel: the
 * Line and Wall profile buttons, and under them the plot with its measured data and its CSV, PNG and SVG. The rules
 * are `panels/lineModel.ts`, the asks and saves `lineControl.ts`, the geometry `panels/overlayChart.ts` (the files'
 * own too); this only draws.
 *
 * The house text rule: a few words on the control, the sentence in the tooltip.
 */
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { Button } from "../components/ui";
import { Tooltip } from "../components/Tooltip";
import { fieldLabel, fieldUnits } from "../panels/fieldsModel";
import { legendOf } from "../panels/legendModel";
import { curveColour, isLinePicking, lineNote } from "../panels/lineModel";
import MeasuredData, { MeasuredMarks } from "../panels/MeasuredData";
import type { MeasuredTarget } from "../panels/measuredModel";
import { axisLabel, lineFigure, overlayChart } from "../panels/overlayChart";
import { useMeasured } from "../panels/useMeasured";
import { useStore } from "../state/store";
import { Chips, Note } from "./controls";
import { clearLine, pressLineButton, pressWallButton, reconcileLine, saveLineCsv, saveLinePng, saveLineSvg, setWallLength } from "./lineControl";
import "./linePlot.css";

const WIDTH = 280;
const HEIGHT = 132;

/** The Line button: lit while a pick waits for a click. */
export function LineButton({ className, children = "Line" }: { className?: string; children?: ReactNode } = {}) {
  const picking = useStore((s) => isLinePicking(s.line.phase) && s.line.kind === "line");
  return (
    <Tooltip label="Click two points on the model to plot the field along the line between them" side="top">
      <Button className={className} active={picking} aria-pressed={picking} onClick={pressLineButton} data-ws="guided-line">
        {children}
      </Button>
    </Tooltip>
  );
}

/** The Wall profile button: lit while it waits for the wall. */
export function WallButton({ className, children = "Wall profile" }: { className?: string; children?: ReactNode } = {}) {
  const picking = useStore((s) => s.line.phase === "pickWall");
  return (
    <Tooltip label="Click a wall to plot the field straight into the fluid from that point: the boundary layer" side="top">
      <Button className={className} active={picking} aria-pressed={picking} onClick={pressWallButton} data-ws="guided-wall">
        {children}
      </Button>
    </Tooltip>
  );
}

/** A wall profile's axes and how far it goes. */
function WallControls() {
  const line = useStore((s) => s.line);
  const setLine = useStore((s) => s.setLine);
  const [draft, setDraft] = useState<string | null>(null);
  const reach = line.along[line.along.length - 1] ?? 0;
  const commit = () => {
    if (draft === null) return;
    const millimetres = Number(draft);
    setDraft(null);
    if (draft.trim() === "") setWallLength(null);
    else if (Number.isFinite(millimetres) && millimetres > 0) setWallLength(millimetres / 1000);
  };
  return (
    <>
      <div className="looks-row">
        <span className="looks-label">Axes</span>
        <Chips<string>
          label="Profile axes"
          value={line.wallUnits && line.plus !== null ? "plus" : "distance"}
          choices={[
            { value: "distance", label: "Distance" },
            { value: "plus", label: "y+ / u+", ...(line.plus === null ? { disabled: line.plusWhy } : {}) },
          ]}
          onChange={(v) => setLine({ ...line, wallUnits: v === "plus" })}
          wide
        />
      </div>
      <div className="looks-row">
        <span className="looks-label">Scale</span>
        <Chips<string>
          label="Distance scale"
          value={line.logX ? "log" : "linear"}
          choices={[
            { value: "linear", label: "Linear" },
            { value: "log", label: "Log" },
          ]}
          onChange={(v) => setLine({ ...line, logX: v === "log" })}
          wide
        />
      </div>
      <Tooltip label="How far from the wall the profile goes, in mm; empty for half way across the fluid" side="top" describe={false}>
        <label className="looks-row">
          <span className="looks-label">Length</span>
          <input
            className="field mono line-length"
            inputMode="decimal"
            aria-label="Length of the profile in millimetres"
            value={draft ?? String(Number((reach * 1000).toPrecision(4)))}
            onChange={(e) => setDraft(e.target.value)}
            onBlur={commit}
            onKeyDown={(e) => {
              if (e.key === "Enter") commit();
              else if (e.key === "Escape") setDraft(null);
            }}
            data-ws="guided-wall-length"
          />
          <span className="muted">mm</span>
        </label>
      </Tooltip>
    </>
  );
}

/** The note and the plot under the buttons; nothing while there is no line. */
export function LinePlot() {
  const line = useStore((s) => s.line);
  const data = useStore((s) => s.results.data);
  const field = useStore((s) => s.results.view.field);
  const resultsSeq = useStore((s) => s.results.seq);
  const sliceOn = useStore((s) => s.results.view.slice);
  const slices = useStore((s) => s.slices);
  const map = useStore((s) => legendOf(s.results.view).map);
  const reverse = useStore((s) => legendOf(s.results.view).reverse);
  const pushToast = useStore((s) => s.pushToast);

  // A new field, new results or a moved slice: the line is asked again along the same two points.
  useEffect(() => {
    reconcileLine();
  }, [field, resultsSeq, sliceOn, slices]);

  const note = lineNote(line);
  const units = line.field === null ? "" : fieldUnits(data, line.field);
  const figure = useMemo(() => (line.field === null ? null : lineFigure(line, fieldLabel(line.field, units), units)), [line, units]);
  const target = useMemo<MeasuredTarget | null>(() => (figure === null ? null : { plot: figure.plot, field: figure.field, axis: "", units: figure.units }), [figure]);
  const measured = useMeasured(target, figure);
  const chart = figure === null ? null : overlayChart(figure.x, figure.y, measured.sets, { width: WIDTH, height: HEIGHT, logX: figure.logX, xUnits: figure.xUnits });
  const save = (work: Promise<unknown>) => void work.catch((e: unknown) => pushToast("error", e instanceof Error ? e.message : "The plot could not be saved"));
  return (
    <>
      {note !== null && (
        <Note tip={note.tip}>{note.text}</Note>
      )}
      {figure !== null && chart !== null && target !== null && (
        <>
          {line.kind === "wall" && <WallControls />}
          <div className="line-plot" data-ws="guided-line-plot">
            <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label={figure.title}>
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
                {axisLabel(figure.xName, chart.unit)}
              </text>
              <path className="line-curve" d={chart.d} style={{ stroke: curveColour(map, reverse) }} />
              <MeasuredMarks points={chart.points} />
            </svg>
            <div className="line-title muted" title={figure.title}>
              {figure.title}
            </div>
          </div>
          <MeasuredData target={target} measured={measured} ws="line-measured" />
        </>
      )}
      {(figure !== null || line.phase === "outside" || line.phase === "failed") && (
        <div className="guided-actions line-actions">
          {figure !== null && (
            <>
              <Tooltip label="Save the distance and the values as a CSV file" side="top">
                <Button onClick={() => save(saveLineCsv())} data-ws="guided-line-csv">
                  CSV
                </Button>
              </Tooltip>
              <Tooltip label="Save the plot with its measured data as a PNG at 2x" side="top">
                <Button onClick={() => save(saveLinePng(measured.sets))} data-ws="guided-line-png">
                  PNG
                </Button>
              </Tooltip>
              <Tooltip label="Save the plot with its measured data as an SVG" side="top">
                <Button onClick={() => save(saveLineSvg(measured.sets))} data-ws="guided-line-svg">
                  SVG
                </Button>
              </Tooltip>
            </>
          )}
          <Tooltip label="Take the line and its plot away" side="top">
            <Button onClick={clearLine} data-ws="guided-line-clear">
              Clear
            </Button>
          </Tooltip>
        </div>
      )}
    </>
  );
}
