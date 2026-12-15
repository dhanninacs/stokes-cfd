/**
 * The "Export animation" dialog: what moves (the time, the camera, a slice or an iso value), over what range, at what
 * rate and size, as numbered PNGs, a video or both; then the progress and Cancel. Mounted once at the window's root
 * and opened from anywhere, as the image export's. The rules are `animationModel.ts`, the work `animationControl.ts`.
 *
 * While it runs the dialog stays in front, so nothing under it can be pressed and change the frames being drawn.
 */
import { useEffect, useMemo, useRef, useState } from "react";
import { create } from "zustand";
import { Button, Segmented } from "../components/ui";
import { Dialog } from "../components/Dialog";
import { Note } from "../components/Note";
import { Tooltip } from "../components/Tooltip";
import { timeText } from "../guided/timeModel";
import { useStore } from "../state/store";
import { canEncodeVideo } from "../viewport/encodeVideo";
import { animationError, animationSource, exportAnimation, type AnimationHandle } from "./animationControl";
import { KIND_WORDS, RATES, SIZES, defaultSettings, kindBlocker, lengthText, planFrames, type AnimationKind, type AnimationOutput, type AnimationSettings, type Axis } from "./animationModel";
import type { AnimationProgress } from "./animationRun";
import "./ExportImageDialog.css";

const useAnimationDialog = create<{ open: boolean; kind: AnimationKind | null }>(() => ({ open: false, kind: null }));

/** Open the dialog, on one kind or on the run's default. */
export function openAnimationDialog(kind: AnimationKind | null = null): void {
  useAnimationDialog.setState({ open: true, kind });
}

function close(): void {
  useAnimationDialog.setState({ open: false });
}

const STEP_WORDS: Record<AnimationProgress["step"], string> = { drawing: "Drawing frame", recording: "Encoding frame", saving: "Saving" };

/** A number that is written back when the text is one, and put back when it is not. */
function Count({ label, value, onCommit, ws, unit }: { label: string; value: number; onCommit: (v: number) => void; ws: string; unit?: string }) {
  const [draft, setDraft] = useState<string | null>(null);
  const commit = () => {
    const parsed = draft === null || draft.trim() === "" ? Number.NaN : Number(draft);
    setDraft(null);
    if (Number.isFinite(parsed)) onCommit(parsed);
  };
  return (
    <>
      <input
        className="field mono export-side"
        inputMode="decimal"
        aria-label={label}
        value={draft ?? String(Number(value.toPrecision(5)))}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === "Enter") commit();
        }}
        data-ws={ws}
      />
      {unit !== undefined && unit !== "" && <span className="muted">{unit}</span>}
    </>
  );
}

function Body({ first }: { first: AnimationKind | null }) {
  const source = useState(animationSource)[0];
  const [settings, setSettings] = useState<AnimationSettings>(() => {
    const base = defaultSettings(source);
    return first !== null && kindBlocker(first, source) === null ? { ...base, kind: first } : base;
  });
  // Assumed until the encoder has answered, which takes a moment and is almost always yes.
  const [video, setVideo] = useState(true);
  const [progress, setProgress] = useState<AnimationProgress | null>(null);
  const [error, setError] = useState("");
  const handle = useRef<AnimationHandle | null>(null);
  const pushToast = useStore((s) => s.pushToast);
  const set = (change: Partial<AnimationSettings>) => setSettings((s) => ({ ...s, ...change }));
  const plan = useMemo(() => planFrames(settings, source), [settings, source]);
  const output: AnimationOutput = video ? settings.output : "frames";
  const busy = progress !== null;
  const iso = source.isoFields.find((f) => f.name === settings.isoField);

  useEffect(() => {
    let live = true;
    void canEncodeVideo(settings.size, settings.rate).then((can) => live && setVideo(can));
    return () => {
      live = false;
    };
  }, [settings.size, settings.rate]);

  const cancel = () => {
    if (busy) handle.current?.cancel();
    else close();
  };

  const run = async () => {
    if ("error" in plan) return;
    setError("");
    setProgress({ step: "drawing", done: 0, total: plan.frames.length });
    try {
      handle.current = exportAnimation({ ...settings, output }, plan.frames, setProgress);
      const result = await handle.current.result;
      if (result.state === "cancelled") {
        pushToast("info", "Animation cancelled");
        setProgress(null);
        return;
      }
      const what = [...(result.saved.frames ? ["PNGs"] : []), ...(result.saved.video ? ["video"] : [])].join(" and ");
      if (result.videoProblem === "") pushToast("ok", `Exported ${plan.frames.length} frames: ${what}`);
      else pushToast("info", `${result.videoProblem}: the frames are saved as PNGs`);
      close();
    } catch (e) {
      setError(animationError(e));
      setProgress(null);
    }
  };

  const share = (label: string, value: number, key: "from" | "to") => {
    const i = ["x", "y", "z"].indexOf(settings.axis);
    const lo = source.bounds?.min[i] ?? 0;
    const extent = (source.bounds?.max[i] ?? 0) - lo;
    return <Count label={label} value={(lo + value * extent) * 1000} unit="mm" onCommit={(mm) => extent > 0 && set({ [key]: Math.min(1, Math.max(0, (mm / 1000 - lo) / extent)) })} ws={`animation-${key}`} />;
  };

  return (
    <Dialog
      open
      title="Export animation"
      onClose={cancel}
      actions={
        <>
          <Button onClick={cancel} data-ws="animation-cancel">
            Cancel
          </Button>
          <Button variant="primary" disabled={busy || "error" in plan} onClick={() => void run()} data-ws="animation-go">
            {busy ? "Exporting…" : "Export"}
          </Button>
        </>
      }
    >
      <div className="export-dialog" data-ws="animation-dialog">
        <fieldset className="animation-fields" disabled={busy}>
          <div className="export-row">
            <span className="muted">Move</span>
            <Tooltip label="The time through a transient run, the camera around the model, a slice through it, or the value of an iso-surface" side="top">
              <div>
                <Segmented<AnimationKind>
                  label="What moves"
                  value={settings.kind}
                  options={(Object.keys(KIND_WORDS) as AnimationKind[]).filter((k) => k !== "time" || source.times.length > 0).map((value) => ({ value, label: KIND_WORDS[value] }))}
                  onChange={(kind) => set({ kind })}
                />
              </div>
            </Tooltip>
          </div>
          {settings.kind === "time" && source.times.length > 0 && (
            <>
              <div className="export-row">
                <span className="muted">Times</span>
                <div className="export-size">
                  {(["fromIndex", "toIndex"] as const).map((key) => (
                    <select key={key} className="field mono" aria-label={key === "fromIndex" ? "First time" : "Last time"} value={settings[key]} onChange={(e) => set({ [key]: Number(e.target.value) })} data-ws={`animation-${key}`}>
                      {source.times.map((t, i) => (
                        <option key={t} value={i}>
                          {timeText(t, false)}
                        </option>
                      ))}
                    </select>
                  ))}
                </div>
              </div>
              <div className="export-row">
                <span className="muted">Every</span>
                <Tooltip label="1 takes every time the run wrote, 2 every second one" side="top">
                  <div className="export-size">
                    <Count label="Take every n-th time" value={settings.every} onCommit={(v) => set({ every: Math.max(1, Math.round(v)) })} ws="animation-every" />
                  </div>
                </Tooltip>
              </div>
            </>
          )}
          {settings.kind === "orbit" && (
            <div className="export-row">
              <span className="muted">Turn</span>
              <Tooltip label="How far the camera goes around the model, from the view on screen; negative turns the other way" side="top">
                <div className="export-size">
                  <Count label="Angle in degrees" value={settings.degrees} unit="°" onCommit={(degrees) => set({ degrees })} ws="animation-degrees" />
                </div>
              </Tooltip>
            </div>
          )}
          {settings.kind === "slice" && (
            <>
              <div className="export-row">
                <span className="muted">Along</span>
                <Segmented<Axis> label="Axis" value={settings.axis} options={(["x", "y", "z"] as const).map((value) => ({ value, label: value.toUpperCase() }))} onChange={(axis) => set({ axis })} />
              </div>
              <div className="export-row">
                <span className="muted">From, to</span>
                <div className="export-size">
                  {share("Start of the sweep", settings.from, "from")}
                  {share("End of the sweep", settings.to, "to")}
                </div>
              </div>
            </>
          )}
          {settings.kind === "iso" && iso !== undefined && (
            <>
              <div className="export-row">
                <span className="muted">Field</span>
                <select
                  className="field"
                  aria-label="Field to contour"
                  value={settings.isoField}
                  onChange={(e) => {
                    const f = source.isoFields.find((x) => x.name === e.target.value)!;
                    const inset = (f.max - f.min) * 0.1;
                    set({ isoField: f.name, isoFrom: f.min + inset, isoTo: f.max - inset });
                  }}
                  data-ws="animation-iso-field"
                >
                  {source.isoFields.map((f) => (
                    <option key={f.name}>{f.name}</option>
                  ))}
                </select>
              </div>
              <div className="export-row">
                <span className="muted">From, to</span>
                <div className="export-size">
                  <Count label="First value" value={settings.isoFrom} onCommit={(isoFrom) => set({ isoFrom })} ws="animation-iso-from" />
                  <Count label="Last value" value={settings.isoTo} unit={iso.units} onCommit={(isoTo) => set({ isoTo })} ws="animation-iso-to" />
                </div>
              </div>
            </>
          )}
          {settings.kind !== "time" && (
            <div className="export-row">
              <span className="muted">Frames</span>
              <div className="export-size">
                <Count label="How many frames" value={settings.count} onCommit={(v) => set({ count: Math.round(v) })} ws="animation-count" />
              </div>
            </div>
          )}
          <div className="export-row">
            <span className="muted">Rate</span>
            <Tooltip label="Frames a second in the video; the PNGs are numbered and have no rate" side="top">
              <div>
                <Segmented<string> label="Frames a second" value={String(settings.rate)} options={RATES.map((r) => ({ value: String(r), label: String(r) }))} onChange={(r) => set({ rate: Number(r) })} />
              </div>
            </Tooltip>
          </div>
          <div className="export-row">
            <span className="muted">Size</span>
            <select className="field mono" aria-label="Size in pixels" value={`${settings.size.w}x${settings.size.h}`} onChange={(e) => set({ size: SIZES.find((s) => `${s.w}x${s.h}` === e.target.value) ?? SIZES[0]! })} data-ws="animation-size">
              {SIZES.map((s) => (
                <option key={s.label} value={`${s.w}x${s.h}`}>
                  {s.label}
                </option>
              ))}
            </select>
          </div>
          <div className="export-row">
            <span className="muted">Background</span>
            <Segmented<"white" | "viewport">
              label="Background"
              value={settings.background}
              options={[
                { value: "white", label: "White" },
                { value: "viewport", label: "Viewport" },
              ]}
              onChange={(background) => set({ background })}
            />
          </div>
          <label className="export-row">
            <span className="muted">Title</span>
            <input className="field" aria-label="Title" placeholder="None" maxLength={120} value={settings.title} onChange={(e) => set({ title: e.target.value })} data-ws="animation-title" />
          </label>
          <div className="export-row">
            <span className="muted">Save as</span>
            {!video ? (
              <Note tip="This window's browser has no video encoder. The PNGs are numbered, so any video program can join them.">PNGs only: no video encoder</Note>
            ) : (
              <Tooltip label="Numbered PNGs in a ZIP, a WebM video, or both" side="top">
                <div>
                  <Segmented<AnimationOutput>
                    label="Save as"
                    value={settings.output}
                    options={[
                      { value: "frames", label: "PNGs" },
                      { value: "video", label: "Video" },
                      { value: "both", label: "Both" },
                    ]}
                    onChange={(next) => set({ output: next })}
                  />
                </div>
              </Tooltip>
            )}
          </div>
        </fieldset>
        {"error" in plan ? (
          <span className="export-size-note warn" data-ws="animation-plan">
            {plan.error}
          </span>
        ) : (
          <span className="export-size-note muted" aria-live="polite" data-ws="animation-plan">
            {progress === null ? lengthText(plan.frames.length, settings.rate) : `${STEP_WORDS[progress.step]}${progress.step === "saving" ? "…" : ` ${Math.min(progress.done + 1, progress.total)} of ${progress.total}`}`}
          </span>
        )}
        {progress !== null && (
          <div className="mesh-bar" role="progressbar" aria-label="Animation progress" aria-valuemin={0} aria-valuemax={progress.total} aria-valuenow={progress.done} data-tone="busy">
            <span style={{ width: `${Math.round((100 * progress.done) / Math.max(1, progress.total))}%` }} />
          </div>
        )}
        {error !== "" && (
          <p className="export-error" role="alert" data-ws="animation-error">
            {error}
          </p>
        )}
      </div>
    </Dialog>
  );
}

/** Mount this once at the window's root (`App.tsx`). It draws nothing until `openAnimationDialog()` is called. */
export default function AnimationDialog() {
  const { open, kind } = useAnimationDialog();
  return open ? <Body first={kind} /> : null;
}
