/**
 * "Suggest a mesh": the server looks at the part and says which mesher and settings suit it (`mesh.advise`,
 * ADR-0071). One short line, the reasons folded under Why, and one press to use it: the
 * same `mesh.configure` an agent sends. In the Guided card and on the Mesh page.
 */
import { useState } from "react";
import { WandSparkles } from "lucide-react";
import { Button } from "../components/ui";
import type { ActionState } from "../guided/useAction";
import { useStore } from "../state/store";
import { useMeshContext } from "./meshRun";
import { readAdvice, type MeshAdviceView } from "./meshAdviceModel";

export default function MeshAdvice({ disabled, action }: { disabled: boolean; action: ActionState }) {
  const execute = useStore((s) => s.execute);
  const meshers = useMeshContext((c) => c.meshers) ?? [];
  const [advice, setAdvice] = useState<MeshAdviceView | null>(null);
  const label = (id: string) => meshers.find((m) => m.id === id)?.label ?? id;

  if (advice === null) {
    return (
      <Button
        data-ws="mesh-advise"
        disabled={disabled}
        title="Look at the part and suggest a mesher, cell sizes and layers. Nothing changes until you use it."
        onClick={() => void action.run(async () => setAdvice(readAdvice(await execute("mesh.advise", {}, { silent: true }), label)))}
      >
        <WandSparkles size={14} aria-hidden="true" />
        Suggest a mesh
      </Button>
    );
  }
  return (
    <div className="flex flex-col gap-1.5" data-ws="mesh-advice" role="group" aria-label="Suggested mesh">
      <p className="text-[12.5px]">{advice.line}</p>
      <details className="muted text-[11.5px]" data-ws="mesh-advice-because">
        <summary className="no-drag cursor-pointer">Why</summary>
        <ul className="flex list-disc flex-col gap-0.5 pl-4 pt-1">
          {advice.because.map((reason) => (
            <li key={reason}>{reason}</li>
          ))}
        </ul>
      </details>
      <div className="flex gap-2">
        <Button
          variant="primary"
          data-ws="mesh-advice-use"
          disabled={disabled}
          onClick={() =>
            void action.run(async () => {
              await execute(advice.call.command, advice.call.params);
              setAdvice(null);
            })
          }
        >
          Use it
        </Button>
        <Button disabled={disabled} onClick={() => setAdvice(null)}>
          Not now
        </Button>
      </div>
    </div>
  );
}
