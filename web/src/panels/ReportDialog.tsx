/**
 * The "Report" dialog: what the report carries besides its tables (the saved views, the plots, a note), and the
 * progress while the pictures are drawn. Mounted once at the window's root and opened from the Results card and the
 * Results panel. The work is `reportControl.ts`.
 *
 * The residuals are drawn here, out of sight, at a page's size: the plot the rest of the app shows is as small as the
 * panel it is in, or not on screen at all.
 */
import { useEffect, useRef, useState } from "react";
import { create } from "zustand";
import { Button, Switch } from "../components/ui";
import { Dialog } from "../components/Dialog";
import { Note } from "../components/Note";
import { Tooltip } from "../components/Tooltip";
import { residualLabel } from "../state/residualSeries";
import { useStore } from "../state/store";
import ResidualPlot from "./ResidualPlot";
import { makeReport, savedViewCount, type PlotOnScreen } from "./reportControl";
import { findSolverSettings, residualTarget } from "./runPanelModel";
import type { StreamExtras } from "./viewsModel";
import "./ExportImageDialog.css";
import { SERIES_COUNT } from "./seriesColours";

const useReportDialog = create<{ open: boolean; stream: StreamExtras | null }>(() => ({ open: false, stream: null }));

/** Open the dialog. `stream`: the streamline seeds the Results card is set to, so the figure on screen comes back whole. */
export function openReportDialog(stream: StreamExtras | null = null): void {
  useReportDialog.setState({ open: true, stream });
}

function close(): void {
  useReportDialog.setState({ open: false });
}

function Body({ stream }: { stream: StreamExtras | null }) {
  const [views, setViews] = useState(true);
  const [plots, setPlots] = useState(true);
  const [notes, setNotes] = useState("");
  const [count, setCount] = useState<number | null>(null);
  const [progress, setProgress] = useState("");
  const [error, setError] = useState("");
  const pushToast = useStore((s) => s.pushToast);
  const log = useStore((s) => s.log);
  const tree = useStore((s) => s.tree);
  const shown = useStore((s) => s.results.data?.run ?? null);
  // The residuals the store holds are the run it follows; another run's are not this report's.
  const follows = useStore((s) => s.run.activeRun);
  const residuals = useStore((s) => s.run.residuals);
  const transient = useStore((s) => s.run.runs.find((r) => r.id === s.results.data?.run)?.transient === true);
  const residualBox = useRef<HTMLDivElement>(null);
  const hasResiduals = residuals !== null && residuals.iterations.length > 0 && follows === shown;
  const busy = progress !== "";

  useEffect(() => {
    let live = true;
    savedViewCount()
      .then((n) => live && setCount(n))
      .catch(() => live && setCount(0));
    return () => {
      live = false;
    };
  }, []);

  const make = async () => {
    setError("");
    setProgress("Drawing…");
    const onScreen: PlotOnScreen[] = hasResiduals
      ? [{ svg: () => residualBox.current?.querySelector<SVGSVGElement>(".run-chart svg") ?? null, title: "Residuals", legend: residuals.fields.map((f, i) => ({ name: residualLabel(f.name), colour: `var(--series-${(i % SERIES_COUNT) + 1})` })) }]
      : [];
    try {
      const left = await makeReport({ views, plots, notes }, stream, onScreen, setProgress);
      for (const line of left) log("info", `report: ${line}`);
      pushToast(left.length === 0 ? "ok" : "info", left.length === 0 ? "Report made" : `Report made. ${left.slice(0, 2).join(" · ")}`);
      close();
    } catch (e) {
      setError(e instanceof Error ? e.message : "The report could not be made");
      setProgress("");
    }
  };

  return (
    <Dialog
      open
      title="Results report"
      onClose={() => !busy && close()}
      actions={
        <>
          <Button disabled={busy} onClick={close}>
            Cancel
          </Button>
          <Button variant="primary" disabled={busy || count === null} onClick={() => void make()} data-ws="report-go">
            {busy ? "Making…" : "Make report"}
          </Button>
        </>
      }
    >
      <div className="export-dialog" data-ws="report-dialog">
        <Note tip="One HTML file with the set-up, the mesh and its quality, the fields, the residuals and the monitors' last values. It opens in any browser and prints to PDF.">One file, ready to print</Note>
        <Tooltip label="A picture of each saved view; with none saved, the view on screen" side="top">
          <div>
            <Switch checked={views} disabled={busy} label={count === null || count === 0 ? "View on screen" : `Saved views (${count})`} onChange={setViews} />
          </div>
        </Tooltip>
        <Tooltip label="The line and wall plots on screen and in the saved views, with their measured data, and the residuals" side="top">
          <div>
            <Switch checked={plots} disabled={busy} label="Plots" onChange={setPlots} />
          </div>
        </Tooltip>
        <label className="export-row">
          <span className="muted">Note</span>
          <input className="field" aria-label="Note" placeholder="None" maxLength={1000} disabled={busy} value={notes} onChange={(e) => setNotes(e.target.value)} data-ws="report-notes" />
        </label>
        {busy && (
          <span className="export-size-note muted" aria-live="polite" data-ws="report-progress">
            {progress}
          </span>
        )}
        {error !== "" && (
          <p className="export-error" role="alert" data-ws="report-error">
            {error}
          </p>
        )}
        {hasResiduals && (
          <div ref={residualBox} className="report-offscreen" aria-hidden="true" inert>
            <ResidualPlot series={residuals} target={residualTarget(findSolverSettings(tree))} transient={transient} fill />
          </div>
        )}
      </div>
    </Dialog>
  );
}

/** Mount this once at the window's root (`App.tsx`). It draws nothing until `openReportDialog()` is called. */
export default function ReportDialog() {
  const { open, stream } = useReportDialog();
  return open ? <Body stream={stream} /> : null;
}
