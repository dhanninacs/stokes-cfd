/**
 * The Mesh card's More area: the refinement regions and the mesh independence check, folded until they are wanted.
 * Both are Full mode's own components, so the two modes show the same list and the same study.
 */
import { useState } from "react";
import MeshStudy from "../../panels/MeshStudy";
import RefineRegions from "../../panels/RefineRegions";
import ResultsSection from "../ResultsSection";

export default function MeshMore({ mesher, disabled }: { mesher: string; disabled: boolean }) {
  const [refine, setRefine] = useState(false);
  const [study, setStudy] = useState(false);
  return (
    <>
      <ResultsSection title="Refine" open={refine} onToggle={() => setRefine((o) => !o)} summary="Smaller cells in one place" ws="guided-mesh-refine">
        <RefineRegions mesher={mesher} disabled={disabled} />
      </ResultsSection>
      <ResultsSection title="Mesh independence" open={study} onToggle={() => setStudy((o) => !o)} summary="Three cell sizes compared" ws="guided-mesh-study">
        <MeshStudy disabled={disabled} />
      </ResultsSection>
    </>
  );
}
