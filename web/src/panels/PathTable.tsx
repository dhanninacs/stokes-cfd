/**
 * A pipe's path as a table of points in millimetres (`pipe`'s `path`, ADR-0065): type a point, add one after it,
 * take one out. The list of numbers the server keeps is metres, and is never shown as JSON.
 */
import { useEffect, useState } from "react";
import { Plus, X } from "lucide-react";
import { Button } from "../components/ui";
import { nextPoint, pathToMm, parseMm, type Point3 } from "./pathModel";
import "./pathTable.css";

const AXES = ["X", "Y", "Z"] as const;

export default function PathTable({ value, disabled = false, onChange }: { value: unknown; disabled?: boolean; /** The whole path, metres. */ onChange: (path: Point3[]) => void }) {
  const points = pathToMm(value);
  /** The text being typed, by "row.axis"; a field shows the stored value again once it is left. */
  const [draft, setDraft] = useState<{ at: string; text: string } | null>(null);
  useEffect(() => setDraft(null), [value]);

  const write = (mm: Point3[]) => onChange(mm.map((p) => p.map((v) => v / 1000) as unknown as Point3));
  const commit = (row: number, axis: number) => {
    if (draft === null || draft.at !== `${row}.${axis}`) return;
    const typed = parseMm(draft.text);
    setDraft(null);
    if (typed === null || typed === points[row]![axis]) return;
    write(points.map((p, i) => (i === row ? (p.map((v, k) => (k === axis ? typed : v)) as unknown as Point3) : p)));
  };

  return (
    <div className="path-table" role="group" aria-label="Path points, mm" data-ws="path-table">
      <div className="path-table-head muted">
        <span>Path, mm</span>
        {AXES.map((a) => (
          <span key={a}>{a}</span>
        ))}
        <span />
      </div>
      {points.map((p, row) => (
        <div key={row} className="path-table-row">
          <span className="muted">{row + 1}</span>
          {AXES.map((a, axis) => {
            const at = `${row}.${axis}`;
            return (
              <input
                key={a}
                className="field mono"
                aria-label={`Point ${row + 1} ${a}`}
                disabled={disabled}
                value={draft?.at === at ? draft.text : String(Number(p[axis]!.toPrecision(7)))}
                onChange={(e) => setDraft({ at, text: e.target.value })}
                onBlur={() => commit(row, axis)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") commit(row, axis);
                  else if (e.key === "Escape") setDraft(null);
                }}
              />
            );
          })}
          <button type="button" className="path-table-remove" aria-label={`Remove point ${row + 1}`} title="Remove this point" disabled={disabled || points.length <= 2} onClick={() => write(points.filter((_, i) => i !== row))}>
            <X size={12} aria-hidden="true" />
          </button>
        </div>
      ))}
      <Button variant="ghost" disabled={disabled} onClick={() => write([...points, nextPoint(points)])} data-ws="path-add">
        <Plus size={12} aria-hidden="true" /> Add a point
      </Button>
    </div>
  );
}
