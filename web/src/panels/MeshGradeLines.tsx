/**
 * The mesh's quality at a glance, for the Guided Mesh card: a line per metric with its worst value, the average
 * where there is one, and good, acceptable or poor; then what to do about a poor one, in a few words.
 */
import { CircleAlert, CircleCheck, CircleHelp } from "lucide-react";
import { Button } from "../components/ui";
import { Note } from "../components/Note";
import { useAction } from "../guided/useAction";
import { useStore } from "../state/store";
import { changesSettings } from "./meshAdviceModel";
import { GRADE_WORDS, adviceOf, gradeTip, metricText, type Grade } from "./meshGrades";
import { useMeshGrades } from "./useMeshGrades";

const ICON: Record<Grade, typeof CircleCheck> = { good: CircleCheck, acceptable: CircleCheck, poor: CircleAlert, unknown: CircleHelp };

export default function MeshGradeLines() {
  const grades = useMeshGrades();
  const execute = useStore((s) => s.execute);
  const action = useAction();
  if (grades === null) return null;
  const advice = adviceOf(grades);
  return (
    <>
      <table className="mesh-quality" aria-label="Mesh quality" data-ws="mesh-grades">
        <tbody>
          {grades.metrics.map((m) => {
            const Icon = ICON[m.grade];
            return (
              <tr key={m.key} data-verdict={m.grade === "poor" ? "warn" : m.grade === "unknown" ? "unknown" : "pass"} title={gradeTip(m)}>
                <th scope="row">{m.label}</th>
                <td className="mesh-q-value">{metricText(m)}</td>
                <td className="mesh-q-verdict">
                  <Icon size={13} aria-hidden="true" />
                  <span>{GRADE_WORDS[m.grade]}</span>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {grades.next.filter(changesSettings).map((step) => (
        <div key={step.problem} className="flex items-center justify-between gap-2" data-ws="mesh-next">
          <Note tip={step.why}>{step.problem}</Note>
          <Button
            disabled={action.busy}
            title="Change the setting that helps. Mesh again to see the difference."
            onClick={() => void action.run(async () => step.call !== null && (await execute(step.call.command, step.call.params)))}
          >
            Fix
          </Button>
        </div>
      ))}
      {advice.map((a) => (
        <Note key={a.text} tip={a.advice} data-ws="mesh-grade-advice">
          {a.text}
        </Note>
      ))}
    </>
  );
}
