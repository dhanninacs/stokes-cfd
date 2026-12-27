/**
 * The measured facts of a body or of the live pick, asked of the server: volume, area, centroid and, for one
 * face, its normal. `PartFacts` and the pick's card draw them as rows; the Guided body row as one line.
 */
import { useEffect, useMemo, useState } from "react";
import { Tooltip } from "../components/Tooltip";
import type { NodeSummary } from "../api/types";
import { describePick, pickAsMembers, useStore } from "../state/store";
import { measuredRows, readMeasured, type Measured } from "./measureModel";
import { readableSi } from "../util/units";

/** A pick grows face by face under a drag: ask once it rests. */
const SETTLE_MS = 150;

/** Runs a measuring command whenever `key` changes; null while it has no answer. An empty key asks nothing. */
function useMeasured(command: string, params: Record<string, unknown>, key: string): Measured | null {
  const execute = useStore((s) => s.execute);
  const [held, setHeld] = useState<{ key: string; measured: Measured | null }>({ key: "", measured: null });
  useEffect(() => {
    if (key === "") return;
    let live = true;
    const timer = window.setTimeout(() => {
      void execute(command, params, { silent: true })
        .then((reply) => live && setHeld({ key, measured: readMeasured(reply) }))
        // No mesh yet, or a pick the server no longer knows: the rows are left out.
        .catch(() => live && setHeld({ key, measured: null }));
    }, SETTLE_MS);
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
    // `key` is `params` as text, with the version of what it names.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [command, key, execute]);
  return held.key === key ? held.measured : null;
}

/** A body's measurement, asked again when its geometry, its state or the project's units change. */
export function useBodyMeasured(node: NodeSummary | null): Measured | null {
  const units = useStore((s) => s.project?.display_units ?? "");
  const p = (node?.params ?? {}) as Record<string, unknown>;
  // A part with no surface yet (still importing, or failed) has nothing to measure: asking would only be refused.
  const ready = typeof p.triangles === "number" && p.triangles > 0;
  const key = node === null || !ready ? "" : JSON.stringify([node.id, p.basis, p.triangles, p.bbox, node.status, units]);
  return useMeasured("geometry.measure", { part: node?.id }, key);
}

/** The rows of a two-column facts grid. */
export function MeasuredRows({ measured }: { measured: Measured | null }) {
  if (measured === null) return null;
  return (
    <>
      {measuredRows(measured).map((row) => (
        <div key={row.label} className="contents" data-ws={`measured-${row.label.toLowerCase().replace(" ", "-")}`}>
          <span className="muted">{row.label}</span>
          <Tooltip label={row.tip} side="top" describe={false}>
            <span className="truncate" style={row.warn ? { color: "var(--warning)" } : undefined}>
              {row.text}
            </span>
          </Tooltip>
        </div>
      ))}
    </>
  );
}

/**
 * What the live pick measures: one face, several faces or several bodies. `titled` names the pick above the
 * rows, for a page that has no pick card to do it.
 */
export function PickFacts({ titled = false }: { titled?: boolean }) {
  const picked = useStore((s) => s.picked);
  const mode = useStore((s) => s.pickMode);
  const units = useStore((s) => s.project?.display_units ?? "");
  const members = useMemo(() => (mode === "face" || mode === "body" ? (pickAsMembers(picked, mode)?.members ?? null) : null), [picked, mode]);
  const measured = useMeasured("geometry.measure_selection", { members }, members === null ? "" : JSON.stringify([members, units]));
  if (measured === null) return null;
  return (
    <div className={titled ? "mb-3" : "px-3 pb-3"} data-ws="pick-facts">
      {titled && <div className="mb-2 text-[12.5px] font-medium">{describePick(picked, mode)}</div>}
      <div role="group" aria-label="Measured" className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-[12.5px]">
        <MeasuredRows measured={measured} />
      </div>
    </div>
  );
}

/** "2000 mm³ · 1000 mm²" under a body's name in Guided; nothing until it is known. */
export function BodyFactsLine({ node }: { node: NodeSummary }) {
  const measured = useBodyMeasured(node);
  if (measured === null) return null;
  const rows = measuredRows(measured);
  const shown = rows.filter((row) => row.label !== "Centroid");
  if (shown.length === 0) return null;
  return (
    <span className="muted guided-row-note" title={rows.map((row) => `${row.label}: ${row.text}`).join("\n")} data-ws="guided-body-facts">
      {shown.map((row) => readableSi(row.text)).join(" · ")}
    </span>
  );
}
