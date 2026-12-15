/**
 * The results report's hands: draw the saved views and the plots, send them to `run.report` with the user's note and
 * download the file it writes. The tables are the server's own; only the pictures are made here, because only the
 * window can draw them. Each saved view is applied, waited for and put back as "Export all" does (`exportAllWith`).
 */
import { useStore } from "../state/store";
import { exportImage } from "../viewport/exportImage";
import { plotSvg, svgPng, type PlotLegend } from "../viewport/plotImage";
import { currentScene } from "../viewport/scene";
import { currentFigure } from "../guided/lineControl";
import { base64Of, readSets } from "./measuredModel";
import { differenceText, figureSvg, type Difference, type LineFigure } from "./overlayChart";
import { getView, listViews, type Execute } from "./viewsApi";
import { applyParsed, currentViewRecord, settleView } from "./viewsControl";
import { readRecord, type StreamExtras } from "./viewsModel";
import { exportAllWith } from "./viewsRun";

/** The size of a view's picture: sharp across a printed page, and small enough for forty of them. */
const VIEW_SIZE = { w: 1280, h: 720 };

export interface ReportChoices {
  views: boolean;
  plots: boolean;
  notes: string;
}

interface ReportFigure {
  caption: string;
  kind: "view" | "plot";
  data: string;
}

/** A plot on screen that the report prints, found when it is needed. */
export interface PlotOnScreen {
  svg: () => SVGSVGElement | null;
  title: string;
  legend: readonly PlotLegend[];
}

async function figureOf(kind: "view" | "plot", caption: string, picture: Blob): Promise<ReportFigure> {
  return { kind, caption: caption.slice(0, 300), data: base64Of(new Uint8Array(await picture.arrayBuffer())) };
}

/** A line or wall plot with its measured points, and the differences in its caption. */
async function plotFigure(now: { figure: LineFigure; colour: string }, where: string): Promise<ReportFigure> {
  const { client } = useStore.getState();
  const { figure } = now;
  const sets = client === null ? [] : readSets(await client.call("results.reference_list", { plot: figure.plot, field: figure.field, axis: "", units: figure.units })).filter((s) => s.fits);
  const said: string[] = [];
  for (const s of sets) {
    const d = await client!.call<Difference>("results.reference_compare", { reference: s.id, x: figure.x, y: figure.y, units: figure.units }).catch(() => null);
    if (d !== null) said.push(`${s.name}: ${differenceText(d, figure.units).text}`);
  }
  const caption = [where === "" ? figure.title : `${where}: ${figure.title}`, ...(said.length > 0 ? [`Difference from the measured data, ${said.join("; ")}`] : [])].join(". ");
  return figureOf("plot", caption, await svgPng(figureSvg(figure, sets, now.colour), 2));
}

/** How many views the project has saved, for the dialog's words. */
export async function savedViewCount(): Promise<number> {
  return (await listViews(useStore.getState().execute as Execute)).length;
}

/**
 * Make the report and download it. Resolves to notes about what came out with less than it asked for; rejects with
 * words for the user. The figure that was on screen is back when it resolves.
 */
export async function makeReport(choices: ReportChoices, stream: StreamExtras | null, plots: readonly PlotOnScreen[], onProgress: (text: string) => void): Promise<string[]> {
  const s = useStore.getState();
  const scene = currentScene();
  const { client } = s;
  const run = s.results.data?.run ?? null;
  if (client === null || run === null || scene === null) throw new Error("Open the results first");
  const execute = s.execute as Execute;
  const pictures: ReportFigure[] = [];
  const lines: ReportFigure[] = [];
  const notes: string[] = [];
  const settings = { scale: 1 as const, size: VIEW_SIZE, background: "white" as const, legend: true, scaleBar: true, title: "" };
  const onScreen = currentFigure();
  if (choices.plots && onScreen !== null) lines.push(await plotFigure(onScreen, ""));

  const views = choices.views ? await listViews(execute) : [];
  if (choices.views && views.length === 0) {
    onProgress("Drawing the view");
    pictures.push(await figureOf("view", "The view on screen", (await exportImage(scene, settings)).blob));
  } else if (views.length > 0) {
    const before = currentViewRecord(stream);
    let at = 0;
    const result = await exportAllWith<ReportFigure>({
      views,
      files: views.map((v) => v.name),
      read: async (view) => {
        const record = await getView(execute, view.id);
        return record === null ? null : readRecord(record);
      },
      apply: applyParsed,
      settle: settleView,
      exportPicture: async () => {
        const name = views[at]!.name;
        const now = currentFigure();
        if (choices.plots && now !== null) lines.push(await plotFigure(now, name));
        return { picture: await figureOf("view", name, (await exportImage(scene, settings)).blob), name };
      },
      download: (picture) => pictures.push(picture),
      // The gap is for a browser's downloads, and there are none here.
      sleep: () => Promise.resolve(),
      before: before === null ? null : readRecord(before),
      onProgress: (p) => {
        at = p.done;
        onProgress(`Drawing ${p.done + 1} of ${p.total}: ${p.name}`);
      },
      errorText: (err) => (err instanceof Error ? err.message : "A view could not be drawn"),
    });
    if (result.stopped !== "") throw new Error(result.stopped);
    notes.push(...result.notes);
  }

  if (choices.plots) {
    for (const plot of plots) {
      const svg = plot.svg();
      if (svg !== null) lines.push(await figureOf("plot", plot.title, await svgPng(plotSvg(svg, plot.title, plot.legend), 2)));
    }
  }
  // The plot on screen is often a saved view's own: it is printed once, under the view's name.
  const printed = lines.filter((l, i) => !lines.some((other, k) => k > i && other.data === l.data));
  onProgress("Writing the report");
  // Silent: the log would hold every picture.
  await execute("run.report", { run, notes: choices.notes.trim(), figures: [...pictures, ...printed] }, { silent: true });
  const link = document.createElement("a");
  link.href = `${client.apiBase.replace(/\/$/, "")}/api/results/report/${encodeURIComponent(run)}?written=1&token=${encodeURIComponent(client.token)}`;
  link.download = `${run}-report.html`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  return notes;
}
