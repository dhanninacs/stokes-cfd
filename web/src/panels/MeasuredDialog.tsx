/**
 * The import of measured data: a CSV file or pasted columns, which columns are x and y and in what units, and the
 * plot they belong to. The server reads the table (`results.reference_preview`) and stores it
 * (`results.reference_add`); a refusal names the line and is shown here, with the form as it was.
 */
import { useEffect, useRef, useState } from "react";
import { Button } from "../components/ui";
import { Dialog } from "../components/Dialog";
import { Tooltip } from "../components/Tooltip";
import { useStore } from "../state/store";
import { MAX_TABLE_BYTES, PLOT_WORDS, addParams, base64Of, defaultXUnits, formOf, nameOfFile, readPreview, withColumn, type ImportForm, type MeasuredPlot, type MeasuredTarget, type TablePreview } from "./measuredModel";
import "./measured.css";

type Table = { text: string } | { data: string; source: string };

const AXES = ["x", "y", "z", "radius"];

function words(error: unknown): string {
  return error instanceof Error ? error.message : String((error as { message?: unknown } | null)?.message ?? error);
}

export default function MeasuredDialog({ target, onClose }: { target: MeasuredTarget; onClose: () => void }) {
  const client = useStore((s) => s.client);
  const execute = useStore((s) => s.execute);
  const input = useRef<HTMLInputElement>(null);
  const [pasted, setPasted] = useState("");
  const [table, setTable] = useState<Table | null>(null);
  const [preview, setPreview] = useState<TablePreview | null>(null);
  const [form, setForm] = useState<ImportForm | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  // The table is read as soon as there is one; a newer one makes an older answer stale.
  useEffect(() => {
    setPreview(null);
    if (table === null || client === null) return;
    let live = true;
    const timer = window.setTimeout(() => {
      const ask = "text" in table ? { text: table.text } : { data: table.data };
      client
        .call("results.reference_preview", ask)
        .then((reply) => {
          if (!live) return;
          const read = readPreview(reply);
          setPreview(read);
          setError(read === null ? "The table needs two columns" : "");
          if (read !== null) setForm((f) => ({ ...formOf(read, target, f?.name ?? ("source" in table ? nameOfFile(table.source) : "Measured")) }));
        })
        .catch((e: unknown) => live && setError(words(e)));
    }, 250);
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
    // The target is the plot the form was opened from; it does not change while the form is open.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [client, table]);

  const take = async (file: File) => {
    if (file.size > MAX_TABLE_BYTES) {
      setError(`${file.name} is over ${MAX_TABLE_BYTES / 1024} KB; keep only the rows compared`);
      return;
    }
    setPasted("");
    setForm(null);
    setTable({ data: base64Of(new Uint8Array(await file.arrayBuffer())), source: file.name });
  };

  const add = async () => {
    if (table === null || form === null) return;
    setBusy(true);
    setError("");
    try {
      // Silent: the log would hold the whole table.
      await execute("results.reference_add", addParams(form, table), { silent: true });
      onClose();
    } catch (e) {
      setError(words(e));
      setBusy(false);
    }
  };

  const change = (patch: Partial<ImportForm>) => setForm((f) => (f === null ? f : { ...f, ...patch }));
  const ready = preview !== null && form !== null && form.name.trim() !== "" && form.x !== form.y && !busy;
  const column = (which: "x" | "y") =>
    preview !== null &&
    form !== null && (
      <>
        <span className="muted">{which === "x" ? "X column" : "Y column"}</span>
        <select className="field" aria-label={`${which} column`} value={form[which]} onChange={(e) => setForm(withColumn(form, which, Number(e.target.value), preview))} data-ws={`measured-${which}`}>
          {preview.columns.map((c, i) => (
            <option key={i} value={i + 1}>
              {c.name}
            </option>
          ))}
        </select>
        <Tooltip label="The column's unit, like mm, m/s or Pa; empty for a plain number" side="top">
          <input className="field mono" aria-label={`${which} unit`} placeholder="no unit" maxLength={40} value={which === "x" ? form.xUnits : form.yUnits} onChange={(e) => change(which === "x" ? { xUnits: e.target.value } : { yUnits: e.target.value })} data-ws={`measured-${which}-units`} />
        </Tooltip>
      </>
    );

  return (
    <Dialog
      open
      wide
      title="Add measured data"
      onClose={onClose}
      actions={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" disabled={!ready} onClick={() => void add()} data-ws="measured-go">
            {busy ? "Adding…" : "Add"}
          </Button>
        </>
      }
    >
      <div className="measured-form" data-ws="measured-dialog">
        <div className="guided-actions">
          <Tooltip label="A CSV file in UTF-8, at most 512 KB and 5000 rows" side="top">
            <Button onClick={() => input.current?.click()} data-ws="measured-file">
              {table !== null && "source" in table ? table.source : "Choose a file…"}
            </Button>
          </Tooltip>
          <input
            ref={input}
            type="file"
            accept=".csv,.txt,.tsv,.dat,text/csv,text/plain"
            hidden
            onChange={(e) => {
              const file = e.target.files?.[0];
              e.target.value = "";
              if (file !== undefined) void take(file).catch((err: unknown) => setError(words(err)));
            }}
          />
        </div>
        <textarea
          className="field mono"
          aria-label="Or paste columns"
          placeholder={"Or paste columns:\ny [mm], U [m/s]\n0, 0\n1, 0.42"}
          spellCheck={false}
          value={pasted}
          onChange={(e) => {
            setPasted(e.target.value);
            setError("");
            setTable(e.target.value.trim() === "" ? null : { text: e.target.value });
          }}
          data-ws="measured-paste"
        />
        {preview !== null && form !== null && (
          <>
            <div className="measured-preview">
              <table aria-label="The first rows">
                <thead>
                  <tr>
                    {preview.columns.map((c, i) => (
                      <th key={i}>{c.name}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {preview.first.map((row, i) => (
                    <tr key={i}>
                      {row.map((cell, k) => (
                        <td key={k} className="mono">
                          {cell}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <span className="muted">{`${preview.rows} rows`}</span>
            <div className="measured-grid">
              {column("x")}
              {column("y")}
              <span className="muted">Name</span>
              <input className="field wide" aria-label="Name" maxLength={80} value={form.name} onChange={(e) => change({ name: e.target.value })} data-ws="measured-name" />
              <span className="muted">Plot</span>
              <select
                className="field"
                aria-label="Plot"
                value={form.plot}
                onChange={(e) => {
                  const plot = e.target.value as MeasuredPlot;
                  change({ plot, axis: plot === "xy" ? form.axis || "x" : "", xUnits: preview.columns[form.x - 1]?.units || defaultXUnits(plot), field: plot === "wall_plus" ? "u_plus" : form.field === "u_plus" ? "U_mag" : form.field });
                }}
                data-ws="measured-plot"
              >
                {(Object.keys(PLOT_WORDS) as MeasuredPlot[]).map((p) => (
                  <option key={p} value={p}>
                    {PLOT_WORDS[p]}
                  </option>
                ))}
              </select>
              {form.plot === "xy" ? (
                <select className="field" aria-label="Coordinate" value={form.axis} onChange={(e) => change({ axis: e.target.value })}>
                  {AXES.map((a) => (
                    <option key={a}>{a}</option>
                  ))}
                </select>
              ) : (
                <span />
              )}
              <span className="muted">Field</span>
              <Tooltip label="The field or report the points measure, by the name the plot uses" side="top">
                <input className="field mono wide" aria-label="Field" maxLength={120} value={form.field} onChange={(e) => change({ field: e.target.value })} data-ws="measured-field" />
              </Tooltip>
            </div>
          </>
        )}
        {error !== "" && (
          <p role="alert" className="guided-error" data-ws="measured-error">
            {error}
          </p>
        )}
      </div>
    </Dialog>
  );
}
