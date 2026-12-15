/**
 * The grades of the mesh in use (`mesh.quality`), asked again whenever that mesh or its measured quality changes.
 * Null while there is no finished mesh, until the answer is in, and from a server that does not grade.
 */
import { useEffect, useMemo, useState } from "react";
import { useStore } from "../state/store";
import { readGrades, type MeshGrades } from "./meshGrades";
import { findMeshNodes } from "./meshPanelModel";

export function useMeshGrades(): MeshGrades | null {
  const tree = useStore((s) => s.tree);
  const connected = useStore((s) => s.connected);
  const execute = useStore((s) => s.execute);
  const [grades, setGrades] = useState<MeshGrades | null>(null);
  const result = useMemo(() => findMeshNodes(tree).result, [tree]);
  const key = result !== null && result.params.state === "done" ? `${result.id}:${JSON.stringify(result.params.quality ?? null)}` : "";
  useEffect(() => {
    if (key === "" || !connected) {
      setGrades(null);
      return;
    }
    let live = true;
    execute("mesh.quality", {}, { silent: true })
      .then((raw) => live && setGrades(readGrades(raw)))
      .catch(() => live && setGrades(null));
    return () => {
      live = false;
    };
  }, [key, connected, execute]);
  return grades;
}
