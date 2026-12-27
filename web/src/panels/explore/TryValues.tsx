/**
 * "Try several values" on the Guided Optimise step: one input, three to seven values of it, one thing to watch, and
 * the case solved for each. It is a study like any other (`study.*`, engine `run`) under a name of its own, so the
 * design table and the plots show it too, and it is there again after a restart. The card holds only what is being
 * typed; the numbers are the server's table, in the project's units.
 */
import { useMemo, useState } from "react";
import { LoaderCircle } from "lucide-react";
import { Note } from "../../components/Note";
import { Button } from "../../components/ui";
import "../../guided/linePlot.css";
import { prettyUnit } from "../../util/units";
import { findNode, useStore } from "../../state/store";
import { openPanelById } from "../paletteItems";
import { cancelStudy, describeError, invoke, showPoint, updateTable } from "./commands";
import type { DataColumn, Dataset } from "./dataset";
import { formatCell, formatTick, withUnit } from "./format";
import { INPUT_GROUPS, STEP_WORDS, headed, tryPlaceholder, tryValues } from "./runEngine";
import { useExplore, useExploreFeed } from "./store";
import { listStudies } from "./study";
import { tryChart } from "./tryChart";
import { useInputs, useMeasures } from "./useRunEngine";

export const TRY_NAME = "try_values";
const WIDTH = 280;
const HEIGHT = 120;
const PAD = 14;

export default function TryValues({ blocked }: { blocked: string | undefined }) {
  useExploreFeed();
  const tree = useStore((s) => s.tree);
  const select = useStore((s) => s.select);
  const inputs = useInputs(true, tree);
  const measures = useMeasures(true, tree);
  const study = useMemo(() => listStudies(tree).find((s) => s.name === TRY_NAME) ?? null, [tree]);
  const shown = useExplore((s) => study !== null && s.studyId === study.id);
  const results = useExplore((s) => s.results);
  const dataset = useExplore((s) => s.dataset);
  const step = useExplore((s) => s.step);
  const updating = useExplore((s) => s.updating > 0);
  const [inputName, setInput] = useState("");
  const [measureName, setMeasure] = useState("");
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const input = inputs.find((i) => i.parameter === inputName) ?? inputs[0];
  const measure = measures.find((m) => m.expression === measureName) ?? measures[0];
  const running = shown && (updating || results?.status === "running");
  const unit = input ? prettyUnit(input.displayUnit) : "";

  const start = async () => {
    if (busy || !input || !measure) return;
    setBusy(true);
    setError("");
    try {
      const values = tryValues(typed, input.displayUnit);
      const { refresh } = useStore.getState();
      if (study !== null) {
        // The values tried before go, with their runs: a new question is a new table.
        await invoke("study.clear", { study: study.id, remove: true }, { toast: false });
        await invoke("node.remove", { node: study.id }, { toast: false });
      }
      const made = await invoke<{ id: string }>("study.create", { name: TRY_NAME, engine: "run", description: "Made by Try several values" }, { toast: false });
      await invoke("study.add_variable", { study: made.id, parameter: input.parameter, values, name: "value" }, { toast: false });
      await invoke("study.add_response", { study: made.id, expression: measure.expression, label: headed(measure.label), name: "answer" }, { toast: false });
      await invoke("study.generate", { study: made.id }, { toast: false });
      await refresh();
      select(made.id);
      await useExplore.getState().refresh();
      await updateTable("all");
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(false);
    }
  };

  const why = blocked ?? (inputs.length === 0 ? "The case has nothing to vary yet" : measures.length === 0 ? "Give the case an inlet and an outlet first" : undefined);
  return (
    <section className="guided-block" aria-label="Try several values" data-ws="try-values">
      <h3 className="guided-block-title">Try several values</h3>
      <label className="guided-field" title="What to change from one run to the next">
        <span>Change</span>
        <select className="field" aria-label="Input to change" value={input?.parameter ?? ""} disabled={running || busy} onChange={(e) => setInput(e.target.value)} data-ws="try-input">
          {INPUT_GROUPS.map(([id, title]) => {
            const items = inputs.filter((i) => i.group === id);
            return items.length === 0 ? null : (
              <optgroup key={id} label={title}>
                {items.map((i) => (
                  <option key={i.parameter} value={i.parameter}>
                    {`${i.label} (${i.display})`}
                  </option>
                ))}
              </optgroup>
            );
          })}
        </select>
      </label>
      <label className="guided-field" title="Three to seven numbers, separated by commas">
        <span>Values{unit ? `, ${unit}` : ""}</span>
        <input className="field" inputMode="decimal" spellCheck={false} autoComplete="off" placeholder={input ? tryPlaceholder(input.display) : "1, 2, 3"} aria-label="Values to try" value={typed} disabled={running || busy} onChange={(e) => setTyped(e.target.value)} data-ws="try-levels" />
      </label>
      <label className="guided-field" title="What to read from each run">
        <span>Watch</span>
        <select className="field" aria-label="Result to watch" value={measure?.expression ?? ""} disabled={running || busy} onChange={(e) => setMeasure(e.target.value)} data-ws="try-measure">
          {measures.map((m) => (
            <option key={m.expression} value={m.expression}>
              {headed(m.label)}
            </option>
          ))}
        </select>
      </label>
      <div className="guided-actions">
        {running ? (
          <Button title="Stop; finished values are kept" onClick={() => void cancelStudy()} data-ws="try-cancel">
            Cancel
          </Button>
        ) : (
          <Button aria-disabled={why !== undefined || undefined} disabled={busy} title={why ?? "Solve the case once for each value, one after another, on copies"} onClick={() => why === undefined && void start()} data-ws="try-run">
            Try them
          </Button>
        )}
        {study !== null && !shown && (
          <Button variant="ghost" onClick={() => select(study.id)}>
            Show the last ones
          </Button>
        )}
        {shown && (
          <Button variant="ghost" onClick={() => openPanelById("design-table")} data-ws="try-table-open">
            Design table
          </Button>
        )}
        {shown && !running && results !== null && results.counts.pending > 0 && (
          <Button title="Run the values that are not finished" onClick={() => void updateTable("all")} data-ws="try-resume">
            Resume
          </Button>
        )}
      </div>
      {why !== undefined && <Note>{why}</Note>}
      {shown && dataset !== null && dataset.rows.length > 0 && <Outcome dataset={dataset} step={step} title={String(findNode(tree, study?.id ?? "")?.children?.[0]?.children?.[0]?.params.parameter ?? "")} />}
      {error !== "" && (
        <p role="alert" className="task-warning-text" data-ws="try-error">
          {error}
        </p>
      )}
    </section>
  );
}

function heading(column: DataColumn, name: string): string {
  return column.unit ? `${name}, ${column.unit}` : name;
}

/** The values and what each gave, as a table and, from two finished ones on, a line. */
function Outcome({ dataset, step, title }: { dataset: Dataset; step: { index: number; step: string } | null; title: string }) {
  const [x, y] = [dataset.inputs[0], dataset.outputs[0]];
  if (x === undefined || y === undefined) return null;
  const name = title.split(/[./]/).filter(Boolean).at(-1)?.replace(/_/g, " ") ?? "value";
  const chart = tryChart(x.values, y.values, WIDTH, HEIGHT, PAD);
  return (
    <>
      <table className="task-table" data-ws="try-table">
        <thead>
          <tr>
            <th scope="col" className="num">
              {heading(x, headed(name))}
            </th>
            <th scope="col" className="num">
              {heading(y, y.title)}
            </th>
          </tr>
        </thead>
        <tbody>
          {dataset.rows.map((row, i) => (
            <tr key={row.index} data-state={row.status}>
              <td className="num">{formatCell(x.values[i]!)}</td>
              <td className="num" title={row.error ?? undefined}>
                {row.status === "done" ? (
                  <button type="button" className="link no-drag" title="Show this run's result" onClick={() => void showPoint(row.index)}>
                    {formatCell(y.values[i]!)}
                  </button>
                ) : row.status === "running" ? (
                  <>
                    <LoaderCircle size={11} className="mesh-spin" aria-hidden="true" /> {step?.index === row.index ? (STEP_WORDS[step.step] ?? "running") : "running"}
                  </>
                ) : row.status === "failed" ? (
                  "failed"
                ) : (
                  "waiting"
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {chart !== null && (
        <div className="line-plot" data-ws="try-plot">
          <div className="line-title">{`${y.title} against ${name}`}</div>
          <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label={`${y.title} against ${name}`}>
            <line className="line-axis" x1={PAD} y1={HEIGHT - 2} x2={WIDTH - PAD} y2={HEIGHT - 2} />
            <path className="line-curve" stroke="var(--accent)" d={chart.path} />
            {chart.points.map((p) => (
              <circle key={p.x} cx={p.x} cy={p.y} r={3} fill="var(--accent)">
                <title>{`${withUnit(formatTick(p.from), x.unit)}: ${withUnit(formatTick(p.to), y.unit)}`}</title>
              </circle>
            ))}
          </svg>
        </div>
      )}
    </>
  );
}
