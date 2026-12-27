/** What the colours of the cut mesh stand for: one row for each kind of cell, with how many the whole mesh has. */
import { useStore } from "../state/store";
import { typeRows } from "./cellTypes";

export function CellLegend() {
  const counts = useStore((s) => s.cellCounts);
  if (counts === null) return null;
  const rows = typeRows(counts);
  if (rows.length === 0) return null;
  return (
    <div className="glass cell-legend" data-ws="cell-legend" role="group" aria-label="Cell types">
      {rows.map((row) => (
        <div key={row.kind} className="cell-legend-row">
          <i style={{ background: row.bar }} aria-hidden="true" />
          <span>{row.label}</span>
          <span className="mono muted">{row.count.toLocaleString("en-GB")}</span>
        </div>
      ))}
      <span className="muted">{rows.some((r) => r.kind === "layer") ? "Wall to top; small to large" : "Small to large"}</span>
    </div>
  );
}
