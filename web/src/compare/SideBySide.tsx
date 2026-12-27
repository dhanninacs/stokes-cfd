/**
 * Side by side: two meshes or two runs cut by the same plane, moved and zoomed together, with both values read at
 * one place. Mounted once at the window's root and opened from the Mesh and Results panels and the palette. The cuts
 * come from `compare.cut`; "Save as a page" has `compare.page` write the same two as a file for any browser.
 *
 * View state only: nothing here changes the model, the mesh in use or the run on screen.
 */
import { useEffect, useMemo, useRef, useState } from "react";
import { ChevronsUpDown, FileDown, Maximize, ZoomIn, ZoomOut } from "lucide-react";
import { create } from "zustand";
import { createPair, niceLength, type Pair, type Probe } from "../../../stokes/post/side_by_side.js";
import { registerAction } from "../app/actions";
import { Dialog } from "../components/Dialog";
import { Note } from "../components/Note";
import { Button, IconButton, Segmented, Switch } from "../components/ui";
import { fieldLabel } from "../panels/fieldsModel";
import { legendOf } from "../panels/legendModel";
import { gradientCssFor } from "../state/colormap";
import { themeAppearance, useStore } from "../state/store";
import { sliderFill } from "../util/slider";
import { formatNumber, prettyUnit } from "../util/units";
import { regionFill } from "../viewport/meshCut";
import { commonRange, lengthText, openingPair, readCut, readSources, readoutText, rgbOf, sharedFields, stopsOf, tableOf, type Axis, type Cut, type Source, type Sources } from "./compareModel";
import "./sideBySide.css";

const useWindow = create<{ open: boolean; wanted: string[] }>(() => ({ open: false, wanted: [] }));

/** Open the window on these meshes or runs (by id), or on the latest two. */
export function openSideBySide(wanted: string[] = []): void {
  useWindow.setState({ open: true, wanted });
}

const AXES: { value: Axis; label: string }[] = [{ value: "x", label: "X" }, { value: "y", label: "Y" }, { value: "z", label: "Z" }];
const POLL_MS = 700;
const NO_FIELD = "";

/** What one side shows: the cut, that it is being made, or why there is none. */
interface Shown {
  cut: Cut | null;
  wait: boolean;
  error: string;
}
const EMPTY: Shown = { cut: null, wait: false, error: "" };

/** One side's cut, asked again until its host has made it. The last one stays on screen meanwhile. */
function useCut(source: string, axis: Axis, offset: number | null, field: string): Shown {
  const execute = useStore((s) => s.execute);
  const [shown, setShown] = useState<Shown>(EMPTY);
  useEffect(() => {
    if (source === "" || offset === null) return;
    let live = true;
    let timer = 0;
    setShown((s) => ({ ...s, wait: true, error: "" }));
    const ask = () => {
      execute("compare.cut", { source, axis, offset, field }, { silent: true })
        .then((raw) => {
          if (!live) return;
          const cut = readCut(raw);
          if (cut === null) timer = window.setTimeout(ask, POLL_MS);
          else setShown({ cut, wait: false, error: "" });
        })
        .catch((e: unknown) => live && setShown({ cut: null, wait: false, error: e instanceof Error ? e.message : "It could not be cut" }));
    };
    // A plane being dragged asks only where it rests.
    timer = window.setTimeout(ask, 200);
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [source, axis, offset, field, execute]);
  return shown;
}

function Pick({ label, value, all, onChange }: { label: string; value: string; all: Source[]; onChange: (id: string) => void }) {
  const group = (kind: Source["kind"], name: string) => {
    const some = all.filter((s) => s.kind === kind);
    if (some.length === 0) return null;
    return (
      <optgroup label={name}>
        {some.map((s) => (
          <option key={s.id} value={s.id}>
            {s.label}
          </option>
        ))}
      </optgroup>
    );
  };
  return (
    <div className="select-wrap">
      <select className="field" aria-label={label} value={value} onChange={(e) => onChange(e.target.value)} data-ws={`sbs-${label.toLowerCase()}`}>
        {group("run", "Runs")}
        {group("mesh", "Meshes")}
      </select>
      <ChevronsUpDown size={13} className="select-chevron" aria-hidden="true" />
    </div>
  );
}

function Pictures({ sources, start }: { sources: Sources; start: [string, string] }) {
  const { all, box } = sources;
  const execute = useStore((s) => s.execute);
  const client = useStore((s) => s.client);
  const pushToast = useStore((s) => s.pushToast);
  const view = useStore((s) => s.results.view);
  const theme = useStore((s) => s.theme);
  const [ids, setIds] = useState(start);
  const [axis, setAxis] = useState<Axis>(() => {
    // Across the shortest side first: the cut that shows the most.
    if (box === null) return "z";
    const size = [0, 1, 2].map((k) => box[k + 3]! - box[k]!);
    return AXES[size.indexOf(Math.min(...size))]!.value;
  });
  const at = AXES.findIndex((a) => a.value === axis);
  const [low, high] = box === null ? [-1, 1] : [box[at]!, box[at + 3]!];
  const [share, setShare] = useState(0.5);
  const offset = low + (high - low) * share;
  const pair = ids.map((id) => all.find((s) => s.id === id));
  const fields = sharedFields(pair);
  const [chosen, setChosen] = useState<string | null>(null);
  const field = chosen === NO_FIELD ? NO_FIELD : (fields.find((f) => f.name === chosen)?.name ?? fields[0]?.name ?? NO_FIELD);
  const [lines, setLines] = useState(true);
  const [probe, setProbe] = useState<Probe | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const isRun = (i: number) => pair[i]?.kind === "run";
  const left = useCut(ids[0], axis, offset, isRun(0) ? field : NO_FIELD);
  const right = useCut(ids[1], axis, offset, isRun(1) ? field : NO_FIELD);
  const shown = [left, right] as const;

  const canvases = useRef<(HTMLCanvasElement | null)[]>([null, null]);
  const drawing = useRef<Pair | null>(null);
  const [, moved] = useState(0);
  useEffect(() => {
    try {
      const made = createPair(canvases.current as HTMLCanvasElement[], { changed: () => moved((n) => n + 1), probed: setProbe });
      drawing.current = made;
      return () => {
        made.destroy();
        drawing.current = null;
      };
    } catch (e) {
      setError(e instanceof Error ? `The pictures cannot be drawn: ${e.message}` : "The pictures cannot be drawn");
      return undefined;
    }
  }, []);
  const put = (i: 0 | 1, cut: Cut | null) =>
    drawing.current?.set(i, cut === null ? null : { ...cut, fills: cut.colours.length > 0 ? cut.colours.map(rgbOf) : cut.names.length > 1 ? cut.names.map((_, k) => rgbOf(regionFill(k, cut.names, cut.kinds))) : undefined });
  useEffect(() => put(0, left.cut), [left.cut]);
  useEffect(() => put(1, right.cut), [right.cut]);
  // Another direction is another picture: it is fitted, not left where the last one was looked at.
  useEffect(() => drawing.current?.fit(), [axis, left.cut === null && right.cut === null]);

  const range = useMemo(() => commonRange([left.cut, right.cut]), [left.cut, right.cut]);
  const legend = legendOf(view, field);
  const table = useMemo(() => tableOf(legend.map, legend.reverse, range ?? [0, 1]), [legend.map, legend.reverse, range]);
  useEffect(() => {
    drawing.current?.look({ table, low: range?.[0] ?? 0, high: range?.[1] ?? 1, field: field !== NO_FIELD && range !== null, lines, ink: themeAppearance(theme) === "light" ? [29, 36, 48] : [12, 14, 17] });
  }, [table, range, field, lines, theme]);

  const units = fields.find((f) => f.name === field)?.units ?? "";
  const look = drawing.current?.view() ?? null;
  const spot = (i: number) => {
    const c = canvases.current[i];
    if (probe === null || look === null || !c) return null;
    return { left: ((probe.u - look.u) / look.wide + 0.5) * c.clientWidth, top: c.clientHeight / 2 - ((probe.v - look.v) / look.wide) * c.clientWidth };
  };
  const bar = (i: number) => {
    const c = canvases.current[i];
    if (look === null || !c || c.clientWidth === 0 || shown[i]!.cut === null) return null;
    const length = niceLength((look.wide / c.clientWidth) * Math.min(130, c.clientWidth * 0.4));
    return { text: lengthText(length), width: (length / look.wide) * c.clientWidth };
  };

  const save = async () => {
    if (client === null) return;
    setSaving(true);
    setError("");
    try {
      const params = { sources: ids, axis, offset, field, ...(range !== null && range[0] < range[1] ? { low: range[0], high: range[1] } : {}), colours: stopsOf(table) };
      for (;;) {
        const made = (await execute("compare.page", params, { silent: true })) as { state?: string };
        if (made.state === "ready") break;
        await new Promise((next) => window.setTimeout(next, POLL_MS));
      }
      const link = document.createElement("a");
      link.href = `${client.apiBase.replace(/\/$/, "")}/api/compare/page?token=${encodeURIComponent(client.token)}`;
      link.download = "side-by-side.html";
      document.body.appendChild(link);
      link.click();
      link.remove();
      pushToast("ok", "Page saved");
    } catch (e) {
      setError(e instanceof Error ? e.message : "The page could not be made");
    } finally {
      setSaving(false);
    }
  };

  const read = probe !== null && field !== NO_FIELD ? readoutText(probe.values, units) : "";
  return (
    <div className="sbs" data-ws="side-by-side">
      <div className="sbs-tools">
        <Segmented label="Cut across" value={axis} options={AXES} onChange={setAxis} />
        <label>
          <span className="muted">Place</span>
          <input type="range" className="slider" min={0} max={1} step={0.005} value={share} style={sliderFill(share, 0, 1)} aria-label="Where the cut is" aria-valuetext={`${formatNumber(offset * 1000, 4)} mm`} disabled={box === null} onChange={(e) => setShare(Number(e.target.value))} data-ws="sbs-place" />
          <span className="mono">{formatNumber(offset * 1000, 4)} mm</span>
        </label>
        {fields.length > 0 && (
          <label>
            <span className="muted">Colour</span>
            <div className="select-wrap">
              <select className="field" aria-label="Colour by" value={field} onChange={(e) => setChosen(e.target.value)} data-ws="sbs-field">
                {fields.map((f) => (
                  <option key={f.name} value={f.name}>
                    {fieldLabel(f.name, f.units)}
                  </option>
                ))}
                <option value={NO_FIELD}>None</option>
              </select>
              <ChevronsUpDown size={13} className="select-chevron" aria-hidden="true" />
            </div>
          </label>
        )}
        <Switch checked={lines} label="Cell edges" onChange={setLines} />
        <span className="flex gap-1">
          <IconButton label="Zoom in" onClick={() => drawing.current?.zoom(0.7)}>
            <ZoomIn size={15} aria-hidden="true" />
          </IconButton>
          <IconButton label="Zoom out" onClick={() => drawing.current?.zoom(1 / 0.7)}>
            <ZoomOut size={15} aria-hidden="true" />
          </IconButton>
          <IconButton label="Fit both" onClick={() => drawing.current?.fit()}>
            <Maximize size={15} aria-hidden="true" />
          </IconButton>
        </span>
        <Button className="ml-auto" disabled={saving || left.cut === null || right.cut === null} title="One file with these two cuts. It opens in any browser." onClick={() => void save()} data-ws="sbs-save">
          <FileDown size={13} aria-hidden="true" /> {saving ? "Saving…" : "Save as a page"}
        </Button>
      </div>
      <div className="sbs-pair">
        {([0, 1] as const).map((i) => {
          const s = shown[i];
          const cross = spot(i);
          const scale = bar(i);
          return (
            <section key={i} className="sbs-side" aria-label={i === 0 ? "Left" : "Right"}>
              <Pick label={i === 0 ? "Left" : "Right"} value={ids[i]} all={all} onChange={(id) => setIds((old) => (i === 0 ? [id, old[1]] : [old[0], id]))} />
              <div className="sbs-frame">
                <canvas ref={(c) => void (canvases.current[i] = c)} tabIndex={0} role="img" aria-label={`${pair[i]?.label ?? ""}. Arrow keys move, plus and minus zoom, 0 fits.`} />
                {cross !== null && <i className="sbs-cross" style={cross} aria-hidden="true" />}
                {scale !== null && (
                  <span className="sbs-scale" aria-hidden="true">
                    {scale.text}
                    <i style={{ width: scale.width }} />
                  </span>
                )}
                {s.wait && (
                  <span className="sbs-wait muted" role="status">
                    Cutting…
                  </span>
                )}
              </div>
              <p className={s.error !== "" ? "mesh-error" : "sbs-note"} role={s.error !== "" ? "alert" : undefined}>
                {s.error !== "" ? s.error : s.cut !== null && s.cut.triangles.length === 0 ? "The plane misses it" : (s.cut?.note ?? "")}
              </p>
            </section>
          );
        })}
      </div>
      <div className="sbs-foot">
        {field !== NO_FIELD && range !== null && (
          <span className="sbs-legend" data-ws="sbs-legend">
            {formatNumber(range[0], 4)}
            <i style={{ background: gradientCssFor(legend.map, legend.reverse, "to right", { min: range[0], max: range[1] }) }} aria-hidden="true" />
            {formatNumber(range[1], 4)}
            <span className="muted">
              {fieldLabel(field, units)}
              {units !== "" && ` (${prettyUnit(units)})`}
            </span>
          </span>
        )}
        {error !== "" ? (
          <span role="alert" className="mesh-error">
            {error}
          </span>
        ) : (
          <span data-ws="sbs-read">{read !== "" ? read : <span className="muted">Drag to move, scroll to zoom</span>}</span>
        )}
      </div>
    </div>
  );
}

function Body({ wanted }: { wanted: string[] }) {
  const execute = useStore((s) => s.execute);
  const [sources, setSources] = useState<Sources | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let live = true;
    execute("compare.sources", {}, { silent: true })
      .then((raw) => live && setSources(readSources(raw)))
      .catch((e: unknown) => live && setError(e instanceof Error ? e.message : "The list could not be read"));
    return () => {
      live = false;
    };
  }, [execute]);
  if (error !== "") {
    return (
      <p role="alert" className="mesh-error">
        {error}
      </p>
    );
  }
  if (sources === null) return <p className="muted">Reading…</p>;
  const start = openingPair(sources.all, wanted);
  if (start === null) return <Note tip="A mesh of each mesher is kept, and every finished run.">Make a mesh first, then compare</Note>;
  return <Pictures sources={sources} start={start} />;
}

/** Mount this once at the window's root (`App.tsx`). It draws nothing until `openSideBySide()` is called. */
export default function SideBySide() {
  const { open, wanted } = useWindow();
  useEffect(() => registerAction("compare.open", () => openSideBySide()), []);
  const close = () => useWindow.setState({ open: false });
  return (
    <Dialog open={open} size="stage" title="Side by side" onClose={close} actions={<Button onClick={close}>Close</Button>}>
      {open && <Body wanted={wanted} />}
    </Dialog>
  );
}
