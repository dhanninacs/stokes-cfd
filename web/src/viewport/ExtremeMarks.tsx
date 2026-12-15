/**
 * The labels of the min/max marks: the value with its units, and which end it is, beside the dot the scene draws.
 * The scene says where (`markLayer.ts`), as it does for the measurement's readout, whose look this shares. It never
 * takes the pointer.
 */
import { useEffect, useState } from "react";
import { useExtremes } from "../panels/extremesControl";
import { marksOf } from "../panels/extremesModel";
import type { PlacedMark } from "./markLayer";
import type { SceneManager } from "./scene";

const NONE: readonly PlacedMark[] = [];

export function ExtremeMarks({ scene }: { scene: SceneManager | null }) {
  const extremes = useExtremes();
  const [placed, setPlaced] = useState<readonly PlacedMark[]>(NONE);
  useEffect(() => {
    if (scene === null) return;
    scene.onMarks = setPlaced;
    return () => {
      scene.onMarks = () => undefined;
    };
  }, [scene]);
  useEffect(() => {
    scene?.setMarks(marksOf(extremes));
  }, [scene, extremes]);
  return (
    <>
      {placed.map((mark) => (
        <div key={mark.id} className="measure-readout" data-ws={`extreme-mark-${mark.id}`} style={{ left: `${mark.x}px`, top: `${mark.y}px`, whiteSpace: "nowrap" }}>
          <span className="measure-readout-label">{mark.label}</span>
          <span className="measure-readout-caption">{mark.caption}</span>
        </div>
      ))}
    </>
  );
}
