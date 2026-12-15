/**
 * `zone.list`, asked again whenever the tree changes, and the outlines of the zones' bodies in the view while a page
 * that shows them is up.
 */
import { useEffect, useState } from "react";
import { NO_OUTLINES, useRefineOverlay } from "../state/refineOverlay";
import { useStore } from "../state/store";
import { readZones, type Zone } from "./zonesModel";

const NONE: Zone[] = [];

/** Every zone; `shown` names the one to outline, "" for all of them. */
export function useZones(shown: string): { zones: Zone[]; error: string } {
  const execute = useStore((s) => s.execute);
  const connected = useStore((s) => s.connected);
  const tree = useStore((s) => s.tree);
  const [zones, setZones] = useState<Zone[]>(NONE);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!connected) return;
    let live = true;
    void execute("zone.list", {}, { silent: true })
      .then((reply) => {
        if (!live) return;
        setZones(readZones(reply));
        setError("");
      })
      .catch((err: unknown) => live && setError(err instanceof Error ? err.message : String(err)));
    return () => {
      live = false;
    };
  }, [tree, connected, execute]);

  useEffect(() => {
    const drawn = zones.filter((z) => shown === "" || z.id === shown);
    useRefineOverlay.setState({ segments: drawn.length === 0 ? NO_OUTLINES : drawn.flatMap((z) => z.outline) });
  }, [zones, shown]);
  useEffect(
    () => () => {
      useRefineOverlay.setState({ segments: NO_OUTLINES });
    },
    [],
  );
  return { zones, error };
}
