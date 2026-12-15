/**
 * The results report (results item 5): one self-contained HTML file with the set-up, the mesh, the numbers, and the
 * saved views and plots as pictures. The button opens `ReportDialog.tsx`, which draws the pictures and asks the
 * server for the file.
 */
import { FileText } from "lucide-react";
import { Button } from "../components/ui";
import { useStore } from "../state/store";
import { Note } from "../components/Note";
import { openReportDialog } from "./ReportDialog";

export default function ReportSection() {
  const ready = useStore((s) => s.client !== null && s.results.data !== null && s.results.data.fields.length > 0);
  return (
    <section className="mesh-section" aria-label="Report" data-ws="results-report">
      <div className="section-title">Report</div>
      <div className="mesh-actions">
        <Button aria-label="Make a report" disabled={!ready} onClick={() => openReportDialog()} data-ws="report-download">
          <FileText size={13} aria-hidden="true" /> Report…
        </Button>
      </div>
      {!ready && (
        <Note className="mesh-hint" tip="Show the results first: the report carries the run's fields.">Show results first</Note>
      )}
    </section>
  );
}
