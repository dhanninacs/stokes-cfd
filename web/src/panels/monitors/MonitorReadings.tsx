/**
 * What a finished run measured: each monitor's last value and its average over the last iterations, with the table as
 * text and as CSV. Draws nothing for a run with none of the user's monitors.
 */
import { ClipboardCopy, Download } from "lucide-react";
import { Button } from "../../components/ui";
import { useStore } from "../../state/store";
import { copyTableText, saveTextFile } from "../monitorsExport";
import { csvFileName } from "../monitorsModel";
import type { RunSummary } from "../runApi";
import { readingsCsv, readingsText, swingText, valueText } from "./monitorApi";

export default function MonitorReadings({ run }: { run: RunSummary | null }) {
  const pushToast = useStore((s) => s.pushToast);
  const readings = run?.userMonitors ?? [];
  if (run === null || readings.length === 0) return null;
  const copy = async () => {
    const ok = await copyTableText(readingsText(readings));
    pushToast(ok ? "ok" : "error", ok ? "Copied the monitor values." : "The clipboard is not available in this window.");
  };
  const save = async () => {
    const name = await saveTextFile(csvFileName(run).replace(/-monitors\.csv$/, "-user-monitors.csv"), readingsCsv(readings), "Export the monitor values");
    if (name !== null) pushToast("ok", `Exported ${name}`);
  };
  return (
    <>
      <table className="mesh-quality" aria-label="Your monitors of the run" data-ws="user-monitors-table">
        <thead>
          <tr>
            <th scope="col" className="muted">
              Monitor
            </th>
            <th scope="col" className="muted">
              Final
            </th>
            <th scope="col" className="muted" title="The average over the last iterations (the monitor's own window)">
              Average
            </th>
          </tr>
        </thead>
        <tbody>
          {readings.map((r) => (
            <tr key={r.name} title={run.convergedOn?.includes(r.name) === true ? `${r.label}. The run converged on it.` : r.label}>
              <th scope="row">{r.name}</th>
              <td className="mesh-q-value">{valueText(r.value, r.unit)}</td>
              <td className="mesh-q-value" title={r.averaged > 1 ? `Over the last ${r.averaged}` : "Read once, on the final fields"}>
                {r.averaged > 1 ? `${valueText(r.average, r.unit)}${swingText(r)}` : "-"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="mesh-actions">
        <Button aria-label="Copy the monitor values" title="Copy the table to the clipboard, tab separated" onClick={() => void copy()} data-ws="user-monitors-copy">
          <ClipboardCopy size={13} aria-hidden="true" />
          Copy
        </Button>
        <Button aria-label="Export the monitor values as CSV" title="Save the table as a CSV file" onClick={() => void save()} data-ws="user-monitors-csv">
          <Download size={13} aria-hidden="true" />
          CSV
        </Button>
      </div>
    </>
  );
}
