/**
 * The save buttons of a plot: its data as CSV and its picture as PNG or SVG. The picture is the plot on screen
 * (`viewport/plotImage.ts` gives it a page's colours, a title and its legend), so every plot saves in one way. The
 * plot is found inside the element this sits beside, by `plot`.
 */
import type { RefObject } from "react";
import { Button } from "../components/ui";
import { Tooltip } from "../components/Tooltip";
import { useStore } from "../state/store";
import { download } from "../viewport/exportImage";
import { plotSvg, saveText, svgPng, type PlotLegend } from "../viewport/plotImage";
import { safeNamePart } from "./exportModel";

interface Props {
  /** The element that holds the plot's `<svg>`. */
  plot: RefObject<HTMLElement | null>;
  /** The file's name without its ending. */
  name: string;
  /** Printed above the plot in a picture. */
  title: string;
  legend?: readonly PlotLegend[];
  /** The plot's data, made when asked for. */
  csv: () => string;
  ws: string;
  /** Small words beside a legend, where a row of buttons has no room. */
  compact?: boolean;
}

export default function PlotSave({ plot, name, title, legend, csv, ws, compact = false }: Props) {
  const pushToast = useStore((s) => s.pushToast);
  const file = safeNamePart(name, 80) || "plot";
  const run = (work: () => Promise<unknown>) => {
    work().catch((e: unknown) => pushToast("error", e instanceof Error ? e.message : "The plot could not be saved"));
  };
  const picture = (): string | null => {
    const svg = plot.current?.querySelector("svg") ?? null;
    return svg === null ? null : plotSvg(svg, title, legend);
  };
  return (
    <div className={compact ? "plot-save compact" : "guided-actions plot-save"} data-ws={ws}>
      <Tooltip label="Save the plot's data as a CSV file" side="top">
        <Button onClick={() => run(() => saveText(csv(), `${file}.csv`, "Save the plot's data"))} data-ws={`${ws}-csv`}>
          CSV
        </Button>
      </Tooltip>
      <Tooltip label="Save the plot as a PNG at 3x" side="top">
        <Button
          onClick={() =>
            run(async () => {
              const text = picture();
              if (text !== null) download(await svgPng(text, 3), `${file}.png`);
            })
          }
          data-ws={`${ws}-png`}
        >
          PNG
        </Button>
      </Tooltip>
      <Tooltip label="Save the plot as an SVG, for a document or a drawing program" side="top">
        <Button
          onClick={() =>
            run(async () => {
              const text = picture();
              if (text !== null) await saveText(text, `${file}.svg`, "Save the plot", "svg");
            })
          }
          data-ws={`${ws}-svg`}
        >
          SVG
        </Button>
      </Tooltip>
    </div>
  );
}
