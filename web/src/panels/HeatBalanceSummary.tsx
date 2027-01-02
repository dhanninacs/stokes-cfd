/**
 * The heat each wall and opening gives the fluid, convection and radiation apart (`results.heat_balance`), and how
 * well it agrees with what the gas gained. Shown for a run with radiation; nothing at all for any other.
 */
import { useEffect, useState } from "react";
import { useStore } from "../state/store";
import { readHeatBalance, solvedRadiation, type HeatBalance } from "./radiationModel";

export default function HeatBalanceSummary({ run }: { run: string | null }) {
  const execute = useStore((s) => s.execute);
  const transient = useStore((s) => run !== null && s.run.runs.find((r) => r.id === run)?.transient === true);
  // Asked again when a run that was being solved ends: it has no balance before.
  const state = useStore((s) => s.run.runs.find((r) => r.id === run)?.state);
  const radiating = useStore((s) => run !== null && solvedRadiation(s.run.runs.find((r) => r.id === run)));
  const shownTime = useStore((s) => (s.results.data !== null && s.results.data.run === run ? s.results.data.time : null));
  const time = transient ? shownTime : null;
  const [answer, setAnswer] = useState<HeatBalance | null>(null);

  useEffect(() => {
    if (run === null || !radiating) {
      setAnswer(null);
      return;
    }
    let live = true;
    execute("results.heat_balance", time === null ? { run } : { run, time }, { silent: true })
      .then((raw) => live && setAnswer(readHeatBalance(raw)))
      .catch(() => live && setAnswer(null));
    return () => {
      live = false;
    };
  }, [run, state, time, radiating, execute]);

  if (answer === null) return null;
  return (
    <div className="streams" data-ws="results-heat-balance">
      <div className="streams-title">Heat by surface</div>
      <table className="streams-table">
        <thead>
          <tr>
            <th scope="col">Surface</th>
            <th scope="col" title="Heat conducted from the surface into the gas, which the flow carries away: positive into the gas">
              Convective
            </th>
            <th scope="col" title="Radiation the surface gives off less what it takes in: positive into the gas">
              Radiative
            </th>
            <th scope="col">Total</th>
          </tr>
        </thead>
        <tbody>
          {answer.rows.map((row) => (
            <tr key={row.key} data-surface={row.name}>
              <th scope="row">{row.name}</th>
              <td>{row.convective}</td>
              <td>{row.radiative}</td>
              <td>{row.total}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {answer.lines.map((line) => (
        <p key={line} className="muted streams-balance" title="The walls' and openings' heat against what the gas gained between inlet and outlet. More than about 1 % means the run has not settled.">
          {line}
        </p>
      ))}
    </div>
  );
}
