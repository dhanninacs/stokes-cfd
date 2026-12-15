/**
 * The min/max marks' controls, for both modes: the readout (value, place and surface of each end, with units) under
 * the Guided card's tools, and the Full panel's section with its toggle. The rules are `extremesModel.ts`.
 */
import { useStore } from "../state/store";
import { Button } from "../components/ui";
import { Note } from "../components/Note";
import { Tooltip } from "../components/Tooltip";
import { toggleExtremes, useExtremes } from "./extremesControl";
import { placeText, rangeNote, surfaceText, valueText } from "./extremesModel";
import { NO_FIELD } from "./fieldsModel";

export const EXTREMES_TIP = "Mark where the shown field is lowest and highest on the surfaces and slices on screen";

/** The two ends, or the state of the ask; nothing while the toggle is off. */
export function ExtremesReadout() {
  const { on, phase, data, message } = useExtremes();
  const span = useStore((s) => s.results.data?.fields.find((f) => f.name === data?.field) ?? null);
  if (!on) return null;
  if (phase === "failed") return <Note tip={message}>No minimum or maximum</Note>;
  if (phase === "loading") return <Note>Finding the minimum and maximum…</Note>;
  if (phase === "idle" || data === null) return <Note tip="Colour the model by a field, with a surface or a slice shown, to mark its ends.">Show a field and a surface</Note>;
  const note = rangeNote(data, span);
  return (
    <>
      <table className="probe-readings" aria-label="Minimum and maximum" data-ws="results-extremes">
        <tbody>
          {(["min", "max"] as const).map((end) => (
            <tr key={end} title={placeText(data[end].position)} data-ws={`results-extremes-${end}`}>
              <td className="muted">{end === "min" ? "Min" : "Max"}</td>
              <td className="muted">{surfaceText(data[end])}</td>
              <td className="mono">{valueText(data[end].value, data.units)}</td>
            </tr>
          ))}
          {(["min", "max"] as const).map((end) => (
            <tr key={`${end}-at`}>
              <td className="muted">{end === "min" ? "Min at" : "Max at"}</td>
              <td className="mono" colSpan={2}>
                {placeText(data[end].position)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {note !== null && <Note tip={note}>Not the whole run's ends</Note>}
    </>
  );
}

/** The Full panel's section. */
export default function ExtremesSection() {
  const on = useExtremes((s) => s.on);
  const ready = useStore((s) => s.results.data !== null && s.results.view.field !== NO_FIELD);
  return (
    <section className="mesh-section" aria-label="Minimum and maximum" data-ws="results-extremes-section">
      <div className="section-title">Min and max</div>
      <div className="guided-actions">
        <Tooltip label={ready || on ? EXTREMES_TIP : "Colour the model by a field first"} side="top">
          <Button active={on} aria-pressed={on} aria-disabled={(!ready && !on) || undefined} onClick={() => (ready || on) && toggleExtremes()} data-ws="results-extremes-toggle">
            {on ? "Marks on" : "Mark min and max"}
          </Button>
        </Tooltip>
      </div>
      <ExtremesReadout />
    </section>
  );
}
