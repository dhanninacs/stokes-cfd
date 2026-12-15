/**
 * "Check mesh independence": the case meshed and solved at three cell sizes, and whether the answer still changes.
 * One component for the Sizing page and the Guided Mesh card. It starts, stops, resumes and removes the project's
 * newest study (`mesh.study_*`), follows it by its `mesh_study.*` events, and shows the chosen output against the
 * cell count in a table, a small plot and the server's own sentence.
 */
import { useCallback, useEffect, useState } from "react";
import { LoaderCircle } from "lucide-react";
import { Note } from "../components/Note";
import { Button } from "../components/ui";
import "../guided/linePlot.css";
import { useStore } from "../state/store";
import { formatCount } from "./meshPanelModel";
import { RESUMABLE, levelWord, newestStudy, readStudyResult, studyChart, studyFraction, studyValue, type Study, type StudyOutput, type StudyResult } from "./meshStudyModel";
import { formatMm } from "./sizingModel";

const WIDTH = 280;
const HEIGHT = 110;
const PAD = 12;

function messageOf(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

export default function MeshStudy({ disabled }: { disabled: boolean }) {
  const execute = useStore((s) => s.execute);
  const client = useStore((s) => s.client);
  const connected = useStore((s) => s.connected);
  const [study, setStudy] = useState<Study | null>(null);
  const [result, setResult] = useState<StudyResult | null>(null);
  const [output, setOutput] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const reload = useCallback(async () => {
    try {
      setStudy(newestStudy(await execute("mesh.study_list", {}, { silent: true })));
    } catch (err) {
      setError(messageOf(err));
    }
  }, [execute]);

  useEffect(() => {
    if (connected) void reload();
  }, [connected, reload]);

  useEffect(() => {
    if (!client) return;
    return client.onEvent((event) => {
      if (event.startsWith("mesh_study.")) void reload();
    });
  }, [client, reload]);

  const finished = study?.state === "done" ? study.id : "";
  useEffect(() => {
    if (finished === "") {
      setResult(null);
      return;
    }
    let live = true;
    void execute("mesh.study_result", { study: finished, ...(output !== "" ? { outputs: [output] } : {}) }, { silent: true })
      .then((reply) => live && setResult(readStudyResult(reply)))
      .catch((err: unknown) => live && setError(messageOf(err)));
    return () => {
      live = false;
    };
  }, [finished, output, execute]);

  const run = async (method: string, params: Record<string, unknown> = {}) => {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await execute(method, params, { silent: true });
      if (method !== "mesh.study_cancel") setOutput("");
      await reload();
    } catch (err) {
      setError(messageOf(err));
    } finally {
      setBusy(false);
    }
  };

  const running = study?.state === "running";
  const shown = result?.outputs[0] ?? null;
  return (
    <div className="mesh-study" data-ws="mesh-study" data-state={study?.state ?? "none"}>
      <div className="guided-actions">
        {!running && (
          <Button
            disabled={disabled || busy || !connected}
            title="Mesh and solve at three cell sizes, 1.5 times apart, on copies of the project"
            onClick={() => void run("mesh.study_create")}
            data-ws="mesh-study-start"
          >
            {study === null ? "Check mesh independence" : "Check again"}
          </Button>
        )}
        {running && (
          <Button disabled={busy} title="Stop the study; finished meshes are kept" onClick={() => void run("mesh.study_cancel")} data-ws="mesh-study-cancel">
            Cancel
          </Button>
        )}
        {study !== null && RESUMABLE.includes(study.state) && (
          <Button disabled={disabled || busy} title="Run the meshes that are not finished" onClick={() => void run("mesh.study_resume", { study: study.id })} data-ws="mesh-study-resume">
            Resume
          </Button>
        )}
        {study !== null && !running && (
          <Button variant="ghost" disabled={busy} title="Delete the study with its three meshes and runs" onClick={() => void run("mesh.study_remove", { study: study.id })} data-ws="mesh-study-remove">
            Remove
          </Button>
        )}
      </div>
      {study === null && <Note tip="Solves the case on a coarser mesh, on this one and on a finer one, and estimates the error the mesh leaves in the answer.">Three meshes, one after another</Note>}
      {running && (
        <div className="mesh-bar" role="progressbar" aria-label="Study progress" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(studyFraction(study) * 100)} data-tone="busy">
          <span style={{ width: `${Math.round(studyFraction(study) * 100)}%` }} />
        </div>
      )}
      {result !== null && result.available.length > 1 && (
        <label className="guided-field">
          <span>Compare</span>
          <select className="field" aria-label="Output to compare" value={shown?.key ?? ""} onChange={(e) => setOutput(e.target.value)} data-ws="mesh-study-output">
            {result.available.map((a) => (
              <option key={a.key} value={a.key}>
                {a.label}
              </option>
            ))}
          </select>
        </label>
      )}
      {study !== null && <LevelsTable study={study} output={shown} />}
      {shown !== null && <StudyPlot output={shown} />}
      {shown !== null && (
        <p className="task-note" data-ws="mesh-study-answer">
          {shown.sentence}
        </p>
      )}
      {result?.cautions.map((caution) => (
        <p key={caution} className="task-note task-warning">
          {caution}
        </p>
      ))}
      {study?.state === "interrupted" && <Note tip="The app closed or the project changed while the study ran. Resume runs what is left.">The study was cut short</Note>}
      {(error !== "" || (study?.error ?? "") !== "") && (
        <p role="alert" className="task-warning-text" data-ws="mesh-study-error">
          {error !== "" ? error : study?.error}
        </p>
      )}
    </div>
  );
}

function LevelsTable({ study, output }: { study: Study; output: StudyOutput | null }) {
  return (
    <table className="task-table">
      <thead>
        <tr>
          <th scope="col">Mesh</th>
          <th scope="col" className="num">
            Base size
          </th>
          <th scope="col" className="num">
            Cells
          </th>
          <th scope="col" className="num">
            {output === null ? "State" : output.units === "" ? "Value" : output.units}
          </th>
        </tr>
      </thead>
      <tbody>
        {study.levels.map((level, i) => (
          <tr key={level.name} data-ws={`mesh-study-${level.name}`}>
            <td>{level.name}</td>
            <td className="num">{formatMm(level.baseSize)}</td>
            <td className="num" title={level.made ? undefined : "Expected"}>
              {level.made ? "" : "~"}
              {formatCount(level.cells)}
            </td>
            <td className="num">
              {level.state === "running" && <LoaderCircle size={11} className="mesh-spin" aria-hidden="true" />} {output === null ? levelWord(level) : studyValue(output.values[i]!)}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** The output against the cell count (logarithmic), with the value the three tend to as a dashed line. */
function StudyPlot({ output }: { output: StudyOutput }) {
  const chart = studyChart(output, WIDTH, HEIGHT, PAD);
  return (
    <div className="line-plot" data-ws="mesh-study-plot">
      <div className="line-title" title="Dashed: the value the three meshes tend to">
        {output.label} against cells
      </div>
      <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label={`${output.label} against the number of cells`}>
        <line className="line-axis" x1={PAD} y1={HEIGHT - 2} x2={WIDTH - PAD} y2={HEIGHT - 2} />
        {chart.limitY !== null && <line className="line-grid" strokeDasharray="4 3" x1={PAD} y1={chart.limitY} x2={WIDTH - PAD} y2={chart.limitY} />}
        <path className="line-curve" stroke="var(--accent)" d={chart.path} />
        {chart.points.map((p, i) => (
          <circle key={output.cells[i]} cx={p.x} cy={p.y} r={3} fill="var(--accent)">
            <title>{`${formatCount(output.cells[i]!)} cells: ${studyValue(output.values[i]!)} ${output.units}`}</title>
          </circle>
        ))}
      </svg>
    </div>
  );
}
