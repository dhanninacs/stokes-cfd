/**
 * Plots as files: an SVG's text as a PNG, a plot on screen as an SVG that stands alone, and the saving of each.
 * A plot drawn by the app takes its colours from the theme's classes; in a file those classes mean nothing, so the
 * copy carries each element's own style, with the axes and the words in dark ink on white, as the image export's page.
 */
import { host } from "../app/host";
import { PAGE, escapeXml } from "../panels/overlayChart";
import { download } from "./exportImage";

/** The classes of a plot's words and rules, whose colours are the page's in a file. */
const GRID = "line-grid, res-grid";
const AXIS = "line-axis, res-axis";
const COPIED = ["stroke", "stroke-width", "stroke-dasharray", "stroke-linecap", "stroke-linejoin", "fill", "opacity", "font-size", "text-anchor"] as const;

export interface PlotLegend {
  name: string;
  /** A CSS colour as the plot uses it (a token is resolved). */
  colour: string;
}

function selectorOf(list: string): string {
  return list
    .split(", ")
    .map((c) => `.${c}`)
    .join(", ");
}

/** The plot `svg` as a file's text: its styles inlined, a title and a legend above it. */
export function plotSvg(svg: SVGSVGElement, title: string, legend: readonly PlotLegend[] = []): string {
  const box = svg.viewBox.baseVal;
  const width = box.width || svg.clientWidth;
  const height = box.height || svg.clientHeight;
  const copy = svg.cloneNode(true) as SVGSVGElement;
  const from = svg.querySelectorAll<SVGElement>("*");
  const to = copy.querySelectorAll<SVGElement>("*");
  from.forEach((element, i) => {
    const target = to[i]!;
    if (element.closest("defs") !== null) return;
    const style = getComputedStyle(element);
    target.removeAttribute("style");
    for (const name of COPIED) {
      const value = style.getPropertyValue(name);
      if (value !== "") target.setAttribute(name, value);
    }
    if (element.tagName === "text") target.setAttribute("fill", PAGE.muted);
    if (element.matches(selectorOf(GRID))) target.setAttribute("stroke", PAGE.grid);
    if (element.matches(selectorOf(AXIS))) target.setAttribute("stroke", PAGE.muted);
    for (const name of ["class", "role", "tabindex", "data-ws"]) target.removeAttribute(name);
  });
  const head = 24 + (legend.length > 0 ? 16 : 0);
  const probe = document.createElement("span");
  svg.parentElement?.appendChild(probe);
  let at = 6;
  const keys = legend.map((l) => {
    probe.style.color = l.colour;
    const colour = getComputedStyle(probe).color;
    const out = `<circle cx="${at + 4}" cy="27" r="3.5" fill="${colour}"/><text x="${at + 11}" y="30.5" font-size="10" fill="${PAGE.muted}">${escapeXml(l.name)}</text>`;
    at += 24 + l.name.length * 5.8;
    return out;
  });
  probe.remove();
  return (
    `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height + head}" viewBox="0 0 ${width} ${height + head}" font-family="${PAGE.font}">` +
    `<rect width="100%" height="100%" fill="#ffffff"/><text x="6" y="15" font-size="12" font-weight="600" fill="${PAGE.ink}">${escapeXml(title)}</text>${keys.join("")}` +
    `<g transform="translate(0 ${head})">${new XMLSerializer().serializeToString(copy).replace(/^<svg[^>]*>|<\/svg>$/g, "")}</g></svg>`
  );
}

/** An SVG's text as a PNG at `scale` times its own size. */
export async function svgPng(text: string, scale = 2): Promise<Blob> {
  const url = URL.createObjectURL(new Blob([text], { type: "image/svg+xml;charset=utf-8" }));
  try {
    const image = new Image();
    image.src = url;
    await image.decode();
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(image.naturalWidth * scale);
    canvas.height = Math.round(image.naturalHeight * scale);
    const ctx = canvas.getContext("2d");
    if (ctx === null) throw new Error("The browser could not make a canvas for the plot.");
    ctx.drawImage(image, 0, 0, canvas.width, canvas.height);
    return await new Promise((resolve, reject) => canvas.toBlob((blob) => (blob === null ? reject(new Error("The browser could not make a PNG of the plot.")) : resolve(blob)), "image/png"));
  } finally {
    URL.revokeObjectURL(url);
  }
}

export type TextKind = "csv" | "svg";
const TYPES: Record<TextKind, { mime: string; filter: string }> = {
  csv: { mime: "text/csv;charset=utf-8", filter: "CSV files (*.csv);;All files (*)" },
  svg: { mime: "image/svg+xml;charset=utf-8", filter: "SVG files (*.svg);;All files (*)" },
};

/** Save text as a file: through the host's dialog when it has one, else a browser download. False when cancelled or refused. */
export async function saveText(text: string, name: string, title: string, kind: TextKind = "csv"): Promise<boolean> {
  if (host.canSaveFiles) {
    const path = await host.pickSaveFile(title, name, TYPES[kind].filter);
    return path ? await host.writeTextFile(path, text) : false;
  }
  download(new Blob([text], { type: TYPES[kind].mime }), name);
  return true;
}
