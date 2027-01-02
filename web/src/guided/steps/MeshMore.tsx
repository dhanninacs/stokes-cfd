/**
 * The Mesh card's More area: the refinement regions, the changes to the mesh, refining by the results and the mesh independence check, folded until they are wanted.
 * They are Full mode's own components, so the two modes show the same list and the same study.
 */
import { useState } from "react";
import MeshEdits from "../../panels/MeshEdits";
import MeshRecipes from "../../panels/MeshRecipes";
import MeshRounds from "../../panels/MeshRounds";
import MeshStudy from "../../panels/MeshStudy";
import MeshTrials from "../../panels/MeshTrials";
import RefineRegions from "../../panels/RefineRegions";
import ResultsSection from "../ResultsSection";

export default function MeshMore({ mesher, disabled }: { mesher: string; disabled: boolean }) {
  const [refine, setRefine] = useState(false);
  const [change, setChange] = useState(false);
  const [trials, setTrials] = useState(false);
  const [rounds, setRounds] = useState(false);
  const [study, setStudy] = useState(false);
  return (
    <>
      <ResultsSection title="Refine" open={refine} onToggle={() => setRefine((o) => !o)} summary="Smaller cells in one place" ws="guided-mesh-refine">
        <RefineRegions mesher={mesher} disabled={disabled} />
      </ResultsSection>
      <ResultsSection title="Change the mesh" open={change} onToggle={() => setChange((o) => !o)} summary="Plates, copies, longer openings" ws="guided-mesh-change">
        <MeshEdits disabled={disabled} />
        <MeshRecipes disabled={disabled} />
      </ResultsSection>
      <ResultsSection title="Compare meshes" open={trials} onToggle={() => setTrials((o) => !o)} summary="Cells and quality side by side" ws="guided-mesh-trials">
        <MeshTrials mesher={mesher} disabled={disabled} />
      </ResultsSection>
      <ResultsSection title="Refine by the results" open={rounds} onToggle={() => setRounds((o) => !o)} summary="Until it settles" ws="guided-mesh-rounds">
        <MeshRounds disabled={disabled} />
      </ResultsSection>
      <ResultsSection title="Mesh independence" open={study} onToggle={() => setStudy((o) => !o)} summary="Three cell sizes compared" ws="guided-mesh-study">
        <MeshStudy disabled={disabled} />
      </ResultsSection>
    </>
  );
}
