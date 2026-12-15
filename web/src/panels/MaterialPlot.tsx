/**
 * A material property against temperature, pressure or strain rate: the values `material.evaluate` returned,
 * drawn as they came. Nothing is computed here but the axes' ranges. The library's own values, when the
 * reply has them, are dots on the method's line, so a fit shows how well it follows its source.
 *
 * A strain rate spans decades, so both of its axes are logarithmic. Colours are the theme's tokens
 * (`explore/plotKit`); the chart is made again when the theme changes.
 */
import { useEffect, useMemo, useRef, useState } from "react";
import uPlot from "uplot";
import "uplot/dist/uPlot.min.css";
import { formatTick } from "./explore/format";
import { PlotTip } from "./explore/PlotTip";
import { readPalette, useElementSize, useThemeEpoch } from "./explore/plotKit";
import { prettyUnit } from "../util/units";
import type { Evaluated, Sweep } from "./materialEditorModel";

const AXIS: Readonly<Record<Sweep, string>> = { temperature: "Temperature", pressure: "Pressure", strain_rate: "Strain rate" };
const COMPONENTS = ["x", "y", "z"] as const;

/** The series of a reply: the method's line (one a direction for an anisotropic solid), then the library's dots. */
function seriesOf(data: Evaluated, property: string): { lines: (number | null)[][]; library: (number | null)[] | null } {
  const entry = data.properties[property];
  const held = entry?.method ?? [];
  const lines = Array.isArray(held[0]) ? (held as (number | null)[][]) : [held as (number | null)[]];
  return { lines, library: entry?.library ?? null };
}

export default function MaterialPlot({ data, property, label }: { data: Evaluated; property: string; label: string }) {
  const host = useRef<HTMLDivElement>(null);
  const chart = useRef<HTMLDivElement>(null);
  const size = useElementSize(host);
  const epoch = useThemeEpoch();
  const [tip, setTip] = useState<{ x: number; y: number; text: string } | null>(null);
  const unit = prettyUnit(data.properties[property]?.unit ?? "");
  const { lines, library } = useMemo(() => seriesOf(data, property), [data, property]);
  const ready = size.width > 60 && size.height > 60;

  useEffect(() => {
    const el = host.current;
    if (el === null || !ready) return;
    const p = readPalette();
    const log = data.sweep === "strain_rate";
    const axis = (text: string, width: number): uPlot.Axis => ({
      stroke: p.muted,
      font: `11px ${p.mono}`,
      label: text,
      labelFont: `11px ${p.sans}`,
      labelSize: 16,
      size: width,
      ticks: { show: false },
      grid: { stroke: p.grid, width: 1 },
      values: (_u, splits) => splits.map((v) => (v === null ? "" : formatTick(v))),
    });
    const padded: uPlot.Scale.Range = (_u, low, high) => {
      const span = (high ?? 0) - (low ?? 0) || Math.abs(high ?? 0) || 1;
      return [(low ?? 0) - span * 0.06, (high ?? 0) + span * 0.06];
    };
    const scale: uPlot.Scale = log ? { distr: 3 } : { range: padded };
    const plot = new uPlot(
      {
        width: size.width,
        height: size.height,
        legend: { show: false },
        padding: [10, 12, 0, 0],
        cursor: { show: true, x: false, y: false, drag: { x: false, y: false, setScale: false } },
        scales: { x: { time: false, ...scale }, y: scale },
        axes: [axis(`${AXIS[data.sweep]} [${data.x_unit}]`, 46), axis(unit === "" ? label : `${label} [${unit}]`, 68)],
        series: [
          {},
          ...lines.map((_, i): uPlot.Series => ({
            label: lines.length > 1 ? `k${COMPONENTS[i]}` : label,
            stroke: p.series[i % p.series.length],
            width: 1.5,
            points: { show: false },
          })),
          ...(library === null
            ? []
            : [{ label: "Library", stroke: p.muted, width: 0, paths: () => null, points: { show: true, size: 4, fill: p.muted, width: 0 } } satisfies uPlot.Series]),
        ],
        hooks: {
          setCursor: [
            (u) => {
              const at = u.cursor.idx;
              const value = at == null ? null : lines[0]?.[at];
              if (at == null || value == null) return setTip(null);
              const from = chart.current?.getBoundingClientRect();
              const over = u.over.getBoundingClientRect();
              const held = library?.[at];
              const values = lines.map((line) => formatTick(line[at] ?? Number.NaN)).join(", ");
              setTip({
                x: over.left - (from?.left ?? 0) + u.valToPos(data.x[at], "x"),
                y: over.top - (from?.top ?? 0) + u.valToPos(value, "y"),
                text: `${formatTick(data.x[at])} ${data.x_unit}: ${values} ${unit}${held == null ? "" : ` · library ${formatTick(held)}`}`,
              });
            },
          ],
        },
      },
      [data.x, ...lines, ...(library === null ? [] : [library])] as uPlot.AlignedData,
      el,
    );
    return () => {
      plot.destroy();
      setTip(null);
    };
  }, [data, lines, library, label, unit, epoch, ready, size.width, size.height]);

  return (
    <div className="relative h-[190px]" data-ws="material-plot" data-sweep={data.sweep}>
      <div ref={chart} className="pl-chart" role="img" aria-label={`${label} against ${AXIS[data.sweep].toLowerCase()}`}>
        <div ref={host} className="pl-chart-host" />
        {tip !== null && <PlotTip x={tip.x} y={tip.y} text={tip.text} />}
      </div>
    </div>
  );
}
