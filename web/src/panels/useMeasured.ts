/**
 * The measured data that belongs to the plot on screen, and how far the computed curve is from each set. Both are
 * asked of the server (`results.reference_list`, `results.reference_compare`) when the plot, the curve or the
 * project's sets change; an undo counts, since the sets are read from the model's tree.
 */
import { useEffect, useMemo, useState } from "react";
import { useStore } from "../state/store";
import type { Difference } from "./overlayChart";
import { readSets, type MeasuredSet, type MeasuredTarget } from "./measuredModel";

export interface Measured {
  /** Every set of this plot and field, those that do not fit included. */
  all: readonly MeasuredSet[];
  /** The sets that are drawn. */
  sets: readonly MeasuredSet[];
  /** By set id; absent while asked, or when the plot has no single curve. */
  differences: Readonly<Record<string, Difference>>;
}

const NO_SETS: readonly MeasuredSet[] = [];
const NO_DIFFERENCES: Readonly<Record<string, Difference>> = {};

/** The ids of the sets in the tree, as one string: a primitive, so a selector may return it. */
function stampOf(tree: { children?: readonly { name: string; children?: readonly { id: string }[] }[] } | null): string {
  const group = tree?.children?.find((n) => n.name === "reference_data");
  return (group?.children ?? []).map((n) => n.id).join(",");
}

/** `curve` null: the plot has no single curve (a cloud of a surface's points), so there is no difference to give. */
export function useMeasured(target: MeasuredTarget | null, curve: { x: readonly number[]; y: readonly number[] } | null): Measured {
  const client = useStore((s) => s.client);
  const stamp = useStore((s) => stampOf(s.tree));
  const [all, setAll] = useState<readonly MeasuredSet[]>(NO_SETS);
  const [differences, setDifferences] = useState(NO_DIFFERENCES);
  const plot = target?.plot ?? null;
  const field = target?.field ?? "";
  const axis = target?.axis ?? "";
  const units = target?.units ?? "";

  useEffect(() => {
    setAll(NO_SETS);
    if (client === null || plot === null || stamp === "") return;
    let live = true;
    client
      .call("results.reference_list", { plot, field, axis, units })
      .then((reply) => {
        if (live) setAll(readSets(reply));
      })
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [client, stamp, plot, field, axis, units]);

  const sets = useMemo(() => all.filter((s) => s.fits), [all]);
  const x = curve?.x ?? null;
  const y = curve?.y ?? null;
  useEffect(() => {
    setDifferences(NO_DIFFERENCES);
    if (client === null || x === null || y === null || sets.length === 0) return;
    let live = true;
    void Promise.all(
      sets.map((s) =>
        client
          .call<Difference>("results.reference_compare", { reference: s.id, x, y, units })
          .then((d) => [s.id, d] as const)
          .catch(() => null),
      ),
    ).then((found) => {
      if (live) setDifferences(Object.fromEntries(found.filter((f): f is readonly [string, Difference] => f !== null)));
    });
    return () => {
      live = false;
    };
  }, [client, sets, x, y, units]);

  return { all, sets, differences };
}
