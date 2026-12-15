/**
 * A run's monitors against its iterations, one at a time: the live plot while it solves and the history after.
 * The value axis carries the monitor's unit; the numbers are the server's (`run.monitor`).
 */
import { useMemo, useState } from "react";
import { Note } from "../../components/Note";
import { robustRange, xyChart } from "../../guided/analyseModel";
import "../../guided/linePlot.css";
import { isRunActive, type RunSummary } from "../runApi";
import { unitText, valueText } from "./monitorApi";
import { useHistories } from "./useMonitors";
import "./monitors.css";

const WIDTH = 300;
const HEIGHT = 130;

export default function MonitorPlot({ run }: { run: RunSummary | null }) {
  const histories = useHistories(run);
  const readings = run?.userMonitors ?? [];
  const [chosen, setChosen] = useState("");
  const active = run !== null && isRunActive(run.state);
  const reading = readings.find((r) => r.name === chosen) ?? readings[0];
  const series = reading === undefined ? undefined : histories.get(reading.name);
  const chart = useMemo(() => {
    if (series === undefined || series.x.length === 0) return null;
    // The start-up spike is marked at the edge rather than left to flatten the rest, as in the History plot.
    const robust = robustRange(series.x, series.y);
    return xyChart([series], WIDTH, HEIGHT, "", "line", robust !== null ? { yRange: robust.range } : {});
  }, [series]);
  if (run === null || reading === undefined) return null;
  const last = series !== undefined && series.y.length > 0 ? series.y[series.y.length - 1]! : reading.value;
  const unit = unitText(reading.unit);
  const against = run.transient === true ? "time (s)" : "iteration";
  return (
    <div className="monitor-plot" data-ws="monitor-plot">
      <div className="looks-row">
        {readings.length > 1 ? (
          <select className="field" aria-label="Monitor to plot" value={reading.name} onChange={(e) => setChosen(e.target.value)} data-ws="monitor-plot-pick">
            {readings.map((r) => (
              <option key={r.name} value={r.name}>
                {r.name}
              </option>
            ))}
          </select>
        ) : (
          <span title={reading.label}>{reading.name}</span>
        )}
        <span className="mesh-q-value" data-ws="monitor-plot-value">
          {valueText(last, reading.unit)}
        </span>
      </div>
      {active && reading.afterRun && <Note tip="This solver cannot evaluate monitors while it solves; they are read from the final fields.">Read after the run</Note>}
      {chart !== null && (
        <div className="line-plot">
          <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label={`${reading.label}${unit !== "" ? ` in ${unit}` : ""} against ${against}. Latest ${valueText(last, reading.unit)}.`}>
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
            <text className="line-tick" x={2} y={HEIGHT - 3}>
              {unit === "" ? "no unit" : unit}
            </text>
            <text className="line-tick" x={chart.x1} y={HEIGHT - 3} textAnchor="end">
              {against}
            </text>
            <path className="line-curve" d={chart.paths[0]} />
          </svg>
        </div>
      )}
    </div>
  );
}
