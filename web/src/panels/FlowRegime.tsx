/**
 * The Reynolds number beside the laminar or turbulent choice, in Guided and in the Solve settings: what
 * `solve.flow_regime` answers for each inlet, and a button that takes its suggestion. It is asked again when
 * the model changes; it changes nothing by itself.
 */
import { useEffect, useState } from "react";
import { Note } from "../components/Note";
import { Button } from "../components/ui";
import { useStore } from "../state/store";
import { prettyDisplay } from "../util/units";
import { callMaterial, refusal } from "./materialApi";
import { inletLine, inletTip, modelWord, type FlowRegimeAnswer } from "./flowRegimeModel";

/** Long enough for the events of one edit to land as one question. */
const SETTLE_MS = 350;

export default function FlowRegime({ onUse, disabled }: { onUse(model: string): Promise<unknown> | void; disabled?: boolean }) {
  const tree = useStore((s) => s.tree);
  const connected = useStore((s) => s.connected);
  const [answer, setAnswer] = useState<FlowRegimeAnswer | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!connected || tree === null) return;
    let live = true;
    const timer = window.setTimeout(() => {
      void callMaterial("solve.flow_regime")
        .then((found) => live && setAnswer(found as FlowRegimeAnswer))
        .catch(() => live && setAnswer(null));
    }, SETTLE_MS);
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [tree, connected]);

  if (answer === null || answer.inlets.length === 0) return null;
  const { suggested_model: suggested, thresholds } = answer;
  const use = async (model: string) => {
    setError("");
    try {
      await onUse(model);
    } catch (err) {
      setError(refusal(err));
    }
  };
  return (
    <div className="guided-readout mt-1" data-ok={answer.agrees === false ? "false" : undefined} data-ws="flow-regime" data-regime={answer.regime ?? ""}>
      {answer.suggestion !== "" && <strong title={`Laminar below ${thresholds.laminar_below}, turbulent above ${thresholds.turbulent_above}: ${thresholds.source}.`}>{answer.suggestion}</strong>}
      {answer.inlets.map((inlet) => (
        <span key={inlet.boundary} className="muted" title={inletTip(inlet)} data-ws="flow-regime-inlet">
          {inletLine(inlet)}
        </span>
      ))}
      {answer.inlets.flatMap((inlet) =>
        (inlet.first_layer ?? []).map((layer) => (
          <span key={`${inlet.boundary}:${layer.y_plus}`} className="muted" title="The flat-plate estimate of the Mesh page, with this inlet's speed and hydraulic diameter">
            {`First cell for y+ ${layer.y_plus} at ${inlet.name}: ${prettyDisplay(layer.display)}`}
          </span>
        )),
      )}
      {answer.compressible && <Note tip="Above Mach 0.3 the density changes with the speed: use the perfect-gas density model.">Compressibility matters here</Note>}
      {suggested !== null && (
        <div className="mt-1">
          <Button onClick={() => void use(suggested)} disabled={disabled} data-ws="flow-regime-use">
            {`Use ${modelWord(suggested)}`}
          </Button>
        </div>
      )}
      {error !== "" && (
        <span role="alert" style={{ color: "var(--danger)" }}>
          {error}
        </span>
      )}
    </div>
  );
}
