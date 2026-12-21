/**
 * Run: how many iterations, Run and Stop, a small residual chart while it goes, and how it ended.
 *
 * Run and Stop are the top bar's own button (`pressRun`), the state line and the bar are the Solve panel's
 * (`stateLine`, `progressFraction`), and the iteration limit is the solver settings' `iterations`, changed by
 * the same `solve.configure` the Solve panel uses.
 */
import { useEffect, useMemo, useState } from "react";
import { CircleAlert, CircleCheck, CircleHelp, CircleX, LoaderCircle, Play, Square } from "lucide-react";
import { Button } from "../../components/ui";
import ResidualPlot from "../../panels/ResidualPlot";
import RunRescue from "../../panels/RunRescue";
import MonitorPlot from "../../panels/monitors/MonitorPlot";
import MonitorQuick from "../../panels/monitors/MonitorQuick";
import { isRunActive } from "../../panels/runApi";
import { configureSolve, loadEngines, pressRun, resumeRun, useRunButton, useRunContext } from "../../panels/runControl";
import { canResume, findSolverSettings, paceLine, progressFraction, residualTarget, stepLimit, type Tone } from "../../panels/runPanelModel";
import { useStore } from "../../state/store";
import GuidedCard from "../GuidedCard";
import { ErrorLine, Note } from "../controls";
import { coresOf, setCores } from "../commands";
import { runLine, type GuidedStep } from "../guidedModel";
import { readCase } from "../guidedTree";
import { CASE_PICKS, CaseQuickSettings } from "./CaseSettingsCard";
import { useAction } from "../useAction";
import RunQueue from "../../panels/RunQueue";
import RunStart from "../../panels/RunStart";
import { PhaseVolumeLine } from "../../panels/FreeSurfaceResults";
import { FREE_SURFACE_ENGINE, isFreeSurfaceEngine } from "../../panels/freeSurfaceModel";
import RunTime from "./RunTime";
import RelaxationOptions from "./RelaxationOptions";
import { selectStep } from "../modeStore";

/** The engines that choose their own linear solver (coupledSimpleFoam): no pressure-solver choice for them. */
const COUPLED = new Set(["coupled.simple", "coupled.gpu"]);
/** The engines that run on the GPU whatever the pressure solver says. */
const GPU_ENGINES = new Set(["coupled.gpu", "gpu.simple", "gpu.pimple", "gpu.fluid", "gpu.vof", "gpu.species", "gpu.adjoint"]);
/** gpuSimpleFoam (ADR-0054), gpuPimpleFoam (ADR-0061), gpuFluidFoam and gpuVoFFoam (ADR-0062 M4), gpuSpeciesFoam and gpuAdjointFoam (M4b): one process, and the pressure always on the GPU (AmgX or gpuAMG). */
const GPU_SIMPLE = new Set(["gpu.simple", "gpu.pimple", "gpu.fluid", "gpu.vof", "gpu.species", "gpu.adjoint"]);
/** gpuFluidFoam, gpuVoFFoam, gpuSpeciesFoam and gpuAdjointFoam solve their pressure with gpuAMG unless AmgX is asked for (ADR-0062 M4, M4b): their "cpu" is gpuAMG. */
const GPU_AMG_DEFAULT = new Set(["gpu.fluid", "gpu.vof", "gpu.species", "gpu.adjoint"]);
/** Where the GPU pays (ADR-0051, ADR-0054): the tooltip of a GPU choice. */
const GPU_ADVICE =
  "On a workstation GPU the GPU pays on large meshes. gpuSimpleFoam ran Stokes' 40k-cell duct 5x faster than serial foamRun and " +
  "measured 12-23x foamRun on 10 cores at 0.6-1M cells; the coupled GPU engine beat 6 cores from about a million cells. " +
  "The GPU pressure solvers alone pay from about a million cells: there gpuAMG was 7-34% faster per step than AmgX.";
/** The pressure solvers, by engine: gpuSimpleFoam has no CPU choice. */
const PRESSURE_OPTIONS: Record<string, string> = { cpu: "CPU (GAMG)", gpu: "GPU (AmgX)", gpu_amg: "GPU (gpuAMG)" };

const TONE_ICON: Record<Tone, typeof CircleCheck> = { neutral: CircleHelp, busy: LoaderCircle, ok: CircleCheck, warn: CircleAlert, bad: CircleX };

export default function RunCard({ step }: { step: GuidedStep }) {
  const tree = useStore((s) => s.tree);
  const setup = useStore((s) => s.setup);
  const run = useStore((s) => s.run.runs[0] ?? null);
  const residuals = useStore((s) => s.run.residuals);
  const residualRun = useStore((s) => s.run.residualRun);
  const starting = useRunContext((c) => c.busy);
  const runError = useRunContext((c) => c.error);
  const button = useRunButton();
  const action = useAction();
  const [draft, setDraft] = useState<string | null>(null);
  const [coresDraft, setCoresDraft] = useState<string | null>(null);
  const [targetDraft, setTargetDraft] = useState<string | null>(null);

  const settings = useMemo(() => findSolverSettings(tree), [tree]);
  const engines = useRunContext((c) => c.engines);
  const enginesLoaded = useRunContext((c) => c.loaded);
  useEffect(() => {
    if (!enginesLoaded) void loadEngines();
  }, [enginesLoaded]);
  // An imported case runs its own controlDict, so the model's Iterations would change nothing it
  // runs; its end time is in the case's own settings above. Cores is the solve's for both.
  const caseId = useMemo(() => readCase(tree)?.id ?? null, [tree]);
  const isCase = caseId !== null;
  // A transient run's steps are its end time over its time step; a steady run's, its iteration limit.
  const limit = isCase ? null : stepLimit(settings);
  const transient = !isCase && settings?.params.transient === true;
  const target = residualTarget(settings);
  const line = runLine(run, limit);
  const pace = paceLine(run);
  const fraction = progressFraction(run, limit);
  const active = run !== null && isRunActive(run.state);
  const stopping = button.label === "Stop";
  const Icon = TONE_ICON[line.tone];
  const hasSeries = residuals !== null && residuals.iterations.length > 0 && residualRun === run?.id;
  const indeterminate = active && (fraction === null || fraction === 0);

  const commit = () => {
    const text = draft;
    setDraft(null);
    if (text === null) return;
    const n = Number(text.trim());
    if (!Number.isInteger(n) || n < 1) {
      action.fail("Iterations is a whole number, 1 or more.");
      return;
    }
    if (n === limit) return;
    void action.run(async () => {
      if (settings === null) await configureSolve({});
      await configureSolve({ values: { iterations: n } });
    });
  };

  // The residual target: the run stops as converged once every residual is below it.
  const commitTarget = () => {
    const text = targetDraft;
    setTargetDraft(null);
    if (text === null) return;
    const v = Number(text.trim());
    if (!Number.isFinite(v) || v <= 0 || v >= 1) {
      action.fail("The residual target is a number between 0 and 1, such as 1e-3.");
      return;
    }
    if (v === target) return;
    void action.run(async () => {
      if (settings === null) await configureSolve({});
      await configureSolve({ values: { residual_target: v } });
    });
  };

  const cores = coresOf(settings);
  const engineId = typeof settings?.params.engine === "string" && settings.params.engine !== "" ? settings.params.engine : (engines.find((e) => e.built)?.id ?? "");
  const stored = settings?.params.pressure_solver;
  const gpuSimple = GPU_SIMPLE.has(engineId);
  // gpuSimpleFoam solves its pressure on the GPU in any case: its "cpu" is AmgX (ADR-0054).
  const pressure = stored === "gpu_amg" ? "gpu_amg" : stored === "gpu" ? "gpu" : GPU_AMG_DEFAULT.has(engineId) ? "gpu_amg" : gpuSimple ? "gpu" : "cpu";
  const pressureChoices = Object.entries(PRESSURE_OPTIONS).filter(([value]) => !(gpuSimple && value === "cpu"));
  const onGpu = GPU_ENGINES.has(engineId) || (!COUPLED.has(engineId) && pressure !== "cpu");
  // gpuSimpleFoam is one process with its pressure on the GPU: choosing it sets both.
  const chooseEngine = (id: string) => {
    if (id === engineId) return;
    void action.run(async () => {
      if (settings === null) await configureSolve({});
      const extra = GPU_SIMPLE.has(id) ? { cores: 1, pressure_solver: pressure === "gpu_amg" || GPU_AMG_DEFAULT.has(id) ? "gpu_amg" : "gpu" } : {};
      await configureSolve({ values: { engine: id, ...extra } });
    });
  };
  // With FoamWin win.17 both GPU pressure solvers run on any number of cores (ADR-0051 addendum).
  const choosePressure = (value: string) => {
    if (value === pressure) return;
    void action.run(async () => {
      if (settings === null) await configureSolve({});
      await configureSolve({ values: { pressure_solver: value } });
    });
  };
  const commitCores = () => {
    const text = coresDraft;
    setCoresDraft(null);
    if (text === null) return;
    const n = Number(text.trim());
    if (!Number.isInteger(n) || n < 1 || n > 256) {
      action.fail("Cores is a whole number from 1 to 256.");
      return;
    }
    if (n !== cores) void action.run(() => setCores(n));
  };

  return (
    <GuidedCard step={step}>
      {isCase && caseId !== null && <CaseQuickSettings caseId={caseId} picks={CASE_PICKS.run} />}
      {/* Steady or transient, shown once a value varies in time (ADR-0022 addendum 2026-11-24). */}
      {!isCase && <RunTime settings={settings} setup={setup} active={active} action={action} />}
      {!isCase && enginesLoaded && engines.length > 0 && (
        <label className="guided-field" title={engines.find((e) => e.id === engineId)?.why || "The program that solves the case."}>
          <span>Solver</span>
          <select
            className="field"
            aria-label="Solver engine"
            value={engineId}
            disabled={active || action.busy}
            onChange={(e) => chooseEngine(e.target.value)}
            data-ws="guided-engine"
          >
            {engines.map((e) => (
              <option key={e.id} value={e.id} disabled={!e.built} title={e.built ? e.why : `Not available: ${e.why}`}>
                {e.label}
                {e.built ? "" : " (unavailable)"}
              </option>
            ))}
          </select>
        </label>
      )}
      {!isCase && enginesLoaded && engineId !== "" && !COUPLED.has(engineId) && engineId !== FREE_SURFACE_ENGINE && (
        <label
          className="guided-field"
          title={
            gpuSimple
              ? "gpuSimpleFoam's pressure solver: NVIDIA AmgX, or FoamWin's own gpuAMG (FoamWin win.17), faster on large meshes."
              : "Where the pressure equation is solved: GAMG on the CPU, or on the GPU with NVIDIA AmgX or FoamWin's own gpuAMG. Needs FoamWin's bin/amgx and the CUDA 12 runtime; gpuAMG and several cores need FoamWin win.17."
          }
        >
          <span>Pressure solver</span>
          <select
            className="field"
            aria-label="Pressure solver"
            value={pressure}
            disabled={active || action.busy}
            onChange={(e) => choosePressure(e.target.value)}
            data-ws="guided-pressure-solver"
          >
            {pressureChoices.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
      )}
      {!isCase && onGpu && <Note tip={GPU_ADVICE} data-ws="guided-gpu-note">The GPU pays on large meshes</Note>}
      {!isCase && settings?.params.transient !== true && <>
      <label className="guided-field">
        <span>Iterations</span>
        <input
          className="field"
          inputMode="numeric"
          spellCheck={false}
          autoComplete="off"
          aria-label="Number of iterations"
          disabled={active || action.busy}
          value={draft ?? (limit === null ? "" : String(limit))}
          placeholder="default"
          onChange={(e) => setDraft(e.target.value)}
          onBlur={commit}
          onKeyDown={(e) => {
            if (e.key === "Enter") e.currentTarget.blur();
            if (e.key === "Escape") setDraft(null);
          }}
          data-ws="guided-iterations"
        />
      </label>
      <label className="guided-field">
        <span>Residual target</span>
        <input
          className="field"
          inputMode="decimal"
          spellCheck={false}
          autoComplete="off"
          aria-label="Residual target"
          title="The run stops as converged once every residual falls below this. Smaller is stricter and takes longer."
          disabled={active || action.busy}
          value={targetDraft ?? (target === null ? "" : target.toExponential().replace(/\.?0+e/, "e").replace("e+", "e"))}
          placeholder="1e-3"
          onChange={(e) => setTargetDraft(e.target.value)}
          onBlur={commitTarget}
          onKeyDown={(e) => {
            if (e.key === "Enter") e.currentTarget.blur();
            if (e.key === "Escape") setTargetDraft(null);
          }}
          data-ws="guided-residual-target"
        />
      </label>
      </>}
      <label className="guided-field">
        <span>Cores</span>
        <input
          className="field"
          inputMode="numeric"
          spellCheck={false}
          autoComplete="off"
          aria-label="Number of processor cores"
          title={
            isCase
              ? "Processor cores the solve uses: the case is split into this many parts and solved over MPI (a single foamRun solve, or the case's own parallel steps). Meshing stays on one core."
              : "Processor cores the solve uses. More cores solve faster; 1 is the safe choice on a laptop."
          }
          disabled={active || action.busy}
          value={coresDraft ?? (cores === null ? "1" : String(cores))}
          onChange={(e) => setCoresDraft(e.target.value)}
          onBlur={commitCores}
          onKeyDown={(e) => {
            if (e.key === "Enter") e.currentTarget.blur();
            if (e.key === "Escape") setCoresDraft(null);
          }}
          data-ws="guided-cores"
        />
      </label>
      {!isCase && <RelaxationOptions settings={settings} disabled={active || action.busy} />}
      {!isCase && <MonitorQuick energy={settings?.params.energy === true} disabled={active || action.busy} />}
      {!isCase && <RunStart settings={settings} disabled={active || action.busy} className="guided-field" />}
      <div className="guided-actions">
        <Button
          variant={stopping ? "default" : "primary"}
          aria-disabled={!button.enabled || undefined}
          title={button.enabled ? (stopping ? "Stop the run" : "Run the simulation") : button.reason}
          onClick={() => button.enabled && pressRun()}
          data-ws="guided-run"
        >
          {stopping ? <Square size={13} fill="currentColor" aria-hidden="true" /> : <Play size={13} fill="currentColor" aria-hidden="true" />}
          {starting && !stopping ? "Starting…" : button.label}
        </Button>
        {!active && canResume(run, limit) && (
          <Button
            aria-disabled={starting || undefined}
            title={`Continue from iteration ${run?.iterations ?? 0} to ${limit ?? "the limit"}, on the saved fields`}
            onClick={() => !starting && void resumeRun()}
            data-ws="guided-resume"
          >
            <Play size={13} aria-hidden="true" />
            Resume
          </Button>
        )}
      </div>
      {!button.enabled && !stopping && <Note>{button.reason}</Note>}
      {!isCase && <RunQueue active={active} />}
      <div className="mesh-state guided-state" data-tone={line.tone} aria-live="polite" data-ws="guided-run-state">
        <Icon size={14} aria-hidden="true" className={line.tone === "busy" ? "mesh-spin" : ""} />
        <span>{line.text}</span>
      </div>
      {active && (
        <div className="mesh-bar" role="progressbar" aria-label="Run progress" aria-valuemin={0} aria-valuemax={100} aria-valuenow={indeterminate || fraction === null ? undefined : Math.round(fraction * 100)} data-indeterminate={indeterminate} data-tone={line.tone}>
          <span style={{ width: `${Math.round((fraction ?? 0) * 100)}%` }} />
        </div>
      )}
      {pace !== null && (
        <Note tip={pace.tip} data-ws="guided-run-pace">
          {pace.text}
        </Note>
      )}
      {!active && <RunRescue run={run} onMesh={() => selectStep("mesh")} />}
      {hasSeries && residuals !== null && (
        <div className="guided-spark" data-ws="guided-residuals">
          <ResidualPlot series={residuals} target={target} transient={transient} fill />
        </div>
      )}
      {run !== null && isFreeSurfaceEngine(settings?.params.engine) && <PhaseVolumeLine run={run.id} active={active} />}
      {!isCase && <MonitorPlot run={run} />}
      <ErrorLine text={runError !== "" ? runError : action.error} />
    </GuidedCard>
  );
}
