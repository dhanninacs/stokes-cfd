import { useEffect, useMemo, useState, useSyncExternalStore } from "react";
import { X } from "lucide-react";
import { applyExportEvent, cancelExport, exportText, readExportEvent, useExportJob } from "../app/exportJobs";
import { currentGhost, subscribeGhost } from "../direct/ghostState";
import { latestOperation, operationFraction, operationText } from "../state/operations";
import { latestProgress, nodeAtPath, progressFraction, progressLabel, progressText } from "../state/parts";
import { useStore } from "../state/store";

interface View {
  text: string;
  /** 0..1, or null while the length of the wait is not known (the file is being read, a run just started). */
  fraction: number | null;
  /** When it last spoke, in ms: the line shows the newest of the imports, the operations and the export. */
  at: number;
  /** Stops it, when this line is where it is stopped from. */
  cancel?: { label: string; run: () => void };
}

/** Stops the import of `root`, or every import while its node is not in the tree yet. */
function cancelImport(root: string): void {
  const { tree, execute } = useStore.getState();
  const node = nodeAtPath(tree, root);
  // `execute` has already said a failure.
  void execute("geometry.cancel_import", node === null ? {} : { node: node.id }).catch(() => undefined);
}

/**
 * A slim line along the top edge of the viewport while something is running: "Reading part.step…",
 * then "Meshing 3 of 12 (coarse)…" with a bar that fills over the coarse and the fine pass, and
 * "Enclosure: cutting 1 body out of the enclosure 60 %" while a geometry operation runs (T-029).
 * It shows the newest of the imports, the operations and the export under way, and is gone when the last one
 * has finished. It keeps its last text while it fades out, so the words do not change under the
 * eye. Only its Cancel (an import's or an export's) takes the pointer. While a body is built after Finish or a pull, the build status line
 * (`direct/DirectLayer.tsx`) says the same words with the time and Cancel, so this line keeps its bar only.
 */
export default function ImportProgressLine() {
  const progress = useStore((s) => s.importProgress);
  const operations = useStore((s) => s.operations);
  const partNodes = useStore((s) => s.partNodes);
  const latest = useMemo(() => latestProgress(progress), [progress]);
  const operation = useMemo(() => latestOperation(operations), [operations]);
  const label = useMemo(() => (latest ? progressLabel(latest, partNodes) : ""), [latest, partNodes]);

  const imported: View | null = latest
    ? { text: progressText(latest, label), fraction: progressFraction(latest), at: latest.at, cancel: { label: "Cancel the import", run: () => cancelImport(latest.root) } }
    : null;
  const running: View | null = operation ? { text: operationText(operation), fraction: operationFraction(operation), at: operation.at } : null;
  const job = useExportJob((s) => s.job);
  const exporting: View | null = job ? { text: exportText(job), fraction: job.fraction, at: job.at, cancel: { label: "Cancel the export", run: () => cancelExport(job.id) } } : null;
  // Two at once is rare (an import while an operation runs); the one that spoke last is the news.
  const view = [running, imported, exporting].reduce((a, b) => (a === null || (b !== null && b.at > a.at) ? b : a));

  // The export's events are read here, where they are shown: this line is on screen in both modes.
  const client = useStore((s) => s.client);
  useEffect(
    () =>
      client?.onEvent((event, data) => {
        const found = readExportEvent(event, data, Date.now());
        if (found !== null) applyExportEvent(found);
      }),
    [client],
  );

  const [kept, setKept] = useState<{ text: string; fraction: number | null } | null>(null);
  const text = view?.text ?? null;
  const now = view?.fraction ?? null;
  useEffect(() => {
    if (text !== null) setKept({ text, fraction: now });
  }, [text, now]);
  const shown = view !== null ? { text: view.text, fraction: view.fraction } : kept;
  const ghost = useSyncExternalStore(subscribeGhost, currentGhost);
  const quiet = ghost !== null && ghost.phase === "build" && (view === null || view === running);
  const fraction = shown?.fraction ?? null;

  return (
    <div className="import-progress" data-active={view !== null} aria-hidden={view === null}>
      <div
        className="import-progress-track"
        role="progressbar"
        aria-label="Progress"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={fraction === null ? undefined : Math.round(fraction * 100)}
        aria-valuetext={shown?.text}
      >
        <div className="import-progress-bar" data-indeterminate={fraction === null} style={fraction === null ? undefined : { width: `${(fraction * 100).toFixed(1)}%` }} />
      </div>
      {!quiet && (
        <div className="import-progress-row">
          <span className="import-progress-label">{shown?.text}</span>
          {view?.cancel !== undefined && (
            <button type="button" className="import-progress-cancel no-drag" aria-label={view.cancel.label} title={view.cancel.label} onClick={view.cancel.run} data-ws="progress-cancel">
              <X size={12} aria-hidden="true" />
              Cancel
            </button>
          )}
        </div>
      )}
    </div>
  );
}
