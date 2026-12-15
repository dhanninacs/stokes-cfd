/**
 * The measured data under a plot: one row a set with its mark, its name, its difference from the computed curve and
 * a × to remove it, and the button that adds one. The sets and differences are `useMeasured.ts`; the import form is
 * `MeasuredDialog.tsx`.
 */
import { useState } from "react";
import { X } from "lucide-react";
import { Button } from "../components/ui";
import { Tooltip } from "../components/Tooltip";
import { useStore } from "../state/store";
import MeasuredDialog from "./MeasuredDialog";
import type { MeasuredTarget } from "./measuredModel";
import { SCREEN_COLOURS, differenceText, type OverlayChart } from "./overlayChart";
import type { Measured } from "./useMeasured";
import "./measured.css";

/** The points of a plot's sets, drawn over its curve: hollow rings, so a curve under them still shows. */
export function MeasuredMarks({ points }: { points: OverlayChart["points"] }) {
  return (
    <>
      {points.map((set, i) => (
        <g key={i} className="measured-points" style={{ stroke: SCREEN_COLOURS[i % SCREEN_COLOURS.length] }} data-ws="measured-points">
          {set.map((p, k) => (
            <circle key={k} className="measured-point" cx={p.x} cy={p.y} r={2.5} style={{ stroke: SCREEN_COLOURS[i % SCREEN_COLOURS.length] }} />
          ))}
        </g>
      ))}
    </>
  );
}

export default function MeasuredData({ target, measured, ws }: { target: MeasuredTarget; measured: Measured; ws: string }) {
  const execute = useStore((s) => s.execute);
  const [adding, setAdding] = useState(false);
  let mark = -1;
  return (
    <div className="measured" data-ws={ws}>
      {measured.all.map((s) => {
        if (s.fits) mark++;
        const difference = measured.differences[s.id];
        const said = !s.fits ? { text: `In ${s.yUnits || "plain numbers"}: not drawn`, tip: `The points are in ${s.yUnits || "plain numbers"} and the plot in ${target.units || "plain numbers"}: they do not measure the same thing` } : difference === undefined ? null : differenceText(difference, target.units);
        return (
          <div key={s.id} className="measured-row" data-ws={`${ws}-set`}>
            <i className="measured-mark" style={{ borderColor: s.fits ? SCREEN_COLOURS[mark % SCREEN_COLOURS.length] : "var(--text-muted)" }} aria-hidden="true" />
            <span className="measured-name" title={s.source === "" ? s.name : `${s.name}, from ${s.source}`}>
              {s.name}
            </span>
            {said !== null && (
              <Tooltip label={said.tip} side="top">
                <span className="measured-difference mono muted" tabIndex={0} data-ws={`${ws}-difference`}>
                  {said.text}
                </span>
              </Tooltip>
            )}
            <Tooltip label={`Remove ${s.name} from the project`} side="top">
              <Button aria-label={`Remove ${s.name}`} onClick={() => void Promise.resolve(execute("results.reference_remove", { reference: s.id })).catch(() => undefined)}>
                <X size={12} aria-hidden="true" />
              </Button>
            </Tooltip>
          </div>
        );
      })}
      <div className="guided-actions">
        <Tooltip label="Import a CSV file or paste columns, drawn as points over this plot and kept with the project" side="top">
          <Button onClick={() => setAdding(true)} data-ws={`${ws}-add`}>
            Add measured data…
          </Button>
        </Tooltip>
      </div>
      {adding && <MeasuredDialog target={target} onClose={() => setAdding(false)} />}
    </div>
  );
}
