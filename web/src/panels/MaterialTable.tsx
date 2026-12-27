/**
 * The table of a piecewise-linear property: two columns of cells, rows added and removed, and a paste of
 * spreadsheet cells anywhere in it, which replaces the rows from that cell on. The unit over each column is the
 * one its numbers are in; the server converts them when the table is applied.
 */
import { useState, type ClipboardEvent } from "react";
import { Plus, X } from "lucide-react";
import { Button, IconButton } from "../components/ui";
import { Note } from "../components/Note";
import { prettyUnit } from "../util/units";
import { numberText, parseTable } from "./materialEditorModel";

type Cells = [string, string];

interface Props {
  rows: readonly Cells[];
  units: Cells;
  /** The units each column can be typed in, SI first. */
  choices: [readonly string[], readonly string[]];
  valueLabel: string;
  /** The first column's heading, when it is not a temperature. */
  axisLabel?: string;
  /** What the hint under the table says on hover. */
  tip?: string;
  disabled?: boolean;
  onRows(rows: Cells[]): void;
  onUnits(units: Cells): void;
}

const HELD = "Copy two columns in a spreadsheet and paste them into any cell. Values are held constant outside the table.";
const EMPTY: readonly Cells[] = [["", ""]];

export default function MaterialTable({ rows, units, choices, valueLabel, axisLabel = "Temperature", tip = HELD, disabled, onRows, onUnits }: Props) {
  const [said, setSaid] = useState("");
  const shown = rows.length === 0 ? EMPTY : rows;
  const labels: Cells = [axisLabel, valueLabel];

  const edit = (index: number, column: 0 | 1, text: string) => {
    onRows(shown.map((row, i): Cells => (i !== index ? row : column === 0 ? [text, row[1]] : [row[0], text])));
  };
  const paste = (index: number, event: ClipboardEvent<HTMLInputElement>) => {
    const { rows: read, skipped } = parseTable(event.clipboardData.getData("text"));
    if (read.length === 0) return; // one value: an ordinary paste into the cell
    event.preventDefault();
    const kept = shown.slice(0, index).filter(([x, y]) => x !== "" || y !== "");
    onRows([...kept, ...read.map(([x, y]): Cells => [numberText(x), numberText(y)])]);
    setSaid(skipped > 0 ? `${read.length} rows read, ${skipped} left out` : `${read.length} rows read`);
  };
  const unit = (column: 0 | 1) => (
    <select
      className="field"
      aria-label={`${labels[column]} unit`}
      title="The unit the numbers below are in"
      value={units[column]}
      disabled={disabled}
      onChange={(e) => onUnits(column === 0 ? [e.target.value, units[1]] : [units[0], e.target.value])}
    >
      {choices[column].map((u) => (
        <option key={u} value={u}>
          {prettyUnit(u)}
        </option>
      ))}
    </select>
  );
  const input = (index: number, column: 0 | 1, row: Cells) => (
    <input
      className="field mono"
      inputMode="decimal"
      autoComplete="off"
      spellCheck={false}
      aria-label={`${labels[column]}, row ${index + 1}`}
      value={row[column]}
      disabled={disabled}
      onChange={(e) => edit(index, column, e.target.value)}
      onPaste={(e) => paste(index, e)}
    />
  );
  return (
    <div data-ws="material-table">
      <div className="grid grid-cols-[1fr_1fr_28px] items-center gap-1 text-[12px]">
        <span className="muted">{labels[0]}</span>
        <span className="muted">{labels[1]}</span>
        <span />
        {unit(0)}
        {unit(1)}
        <span />
      </div>
      <div className="mt-1 flex max-h-[220px] flex-col gap-1 overflow-x-hidden overflow-y-auto">
        {shown.map((row, index) => (
          <div key={index} className="grid grid-cols-[1fr_1fr_28px] items-center gap-1">
            {input(index, 0, row)}
            {input(index, 1, row)}
            <IconButton label={`Remove row ${index + 1}`} onClick={() => onRows(shown.filter((_, i) => i !== index))} disabled={disabled}>
              <X size={12} />
            </IconButton>
          </div>
        ))}
      </div>
      <div className="mt-1 flex items-center justify-between gap-2">
        <Button onClick={() => onRows([...shown, ["", ""]])} disabled={disabled}>
          <Plus size={13} /> Row
        </Button>
        <Note tip={tip}>
          {said === "" ? "Paste from a spreadsheet" : said}
        </Note>
      </div>
    </div>
  );
}
