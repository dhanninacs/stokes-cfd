/**
 * Plots in the Results panel (Full mode): the plot over a line, the profile from a wall and the Analyse tabs (surface
 * report, a field against a coordinate, histogram, history, functions). The blocks are the Guided Results card's own,
 * so both modes plot, save and compare with measured data in one way.
 */
import { AlignStartVertical, Spline } from "lucide-react";
import AnalyseBlock from "../guided/AnalyseBlock";
import { LineButton, LinePlot, WallButton } from "../guided/LineBlock";
import { useStore } from "../state/store";
import { Note } from "../components/Note";

export default function PlotsSection() {
  const ready = useStore((s) => s.results.data !== null);
  return (
    <section className="mesh-section" aria-label="Plots" data-ws="results-plots">
      <div className="section-title">Plots</div>
      {ready ? (
        <>
          <div className="guided-actions">
            <LineButton>
              <Spline size={13} aria-hidden="true" /> Line
            </LineButton>
            <WallButton>
              <AlignStartVertical size={13} aria-hidden="true" /> Wall profile
            </WallButton>
          </div>
          <LinePlot />
          <AnalyseBlock />
        </>
      ) : (
        <Note className="mesh-hint" tip="Show the results first: the plots read the run's fields.">Show results first</Note>
      )}
    </section>
  );
}
