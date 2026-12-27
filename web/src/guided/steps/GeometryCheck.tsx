/**
 * "Check for meshing" on the Geometry card: `geometry.check` on every body, before a mesher fails on one. It says
 * what is wrong in the server's words and what to do about it; the answer goes when the bodies change.
 */
import { useEffect, useRef, useState } from "react";
import { ShieldCheck } from "lucide-react";
import { Button } from "../../components/ui";
import { useStore } from "../../state/store";
import { checkLine, readGeometryCheck, type GeometryCheck as Checked } from "./geometryCheckModel";

const ASK_EVERY_MS = 700;
/** About three minutes: past that the surfaces' answer stands. */
const MAX_ASKS = 260;

export default function GeometryCheck({ bodies, disabled }: { /** Changes when the bodies do. */ bodies: string; disabled: boolean }) {
  const execute = useStore((s) => s.execute);
  const [busy, setBusy] = useState(false);
  const [answer, setAnswer] = useState<Checked | null>(null);
  /** Counts the bodies' changes: a check under way for earlier ones stops asking. */
  const epoch = useRef(0);
  useEffect(() => {
    setAnswer(null);
    return () => {
      epoch.current += 1;
    };
  }, [bodies]);

  const check = async () => {
    setBusy(true);
    const mine = epoch.current;
    try {
      // The surfaces are answered at once, the CAD faces by a background job. The server will not wait for it on
      // the thread commands run on, so the same question is asked until it is done; a running job is not restarted.
      for (let tries = 0; tries < MAX_ASKS && epoch.current === mine; tries++) {
        const now = readGeometryCheck(await execute("geometry.check", { part: "/geometry" }, { quiet: true }));
        if (epoch.current !== mine) return;
        setAnswer(now);
        if (now === null || !now.running) return;
        await new Promise((done) => setTimeout(done, ASK_EVERY_MS));
      }
    } catch {
      setAnswer(null); // `execute` said why
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="geometry-check" data-ws="guided-geometry-check">
      <Button disabled={disabled || busy} title="Looks for gaps, overlaps and faces too small to mesh" onClick={() => void check()}>
        <ShieldCheck size={14} aria-hidden="true" />
        {busy ? "Checking…" : answer === null ? "Check for meshing" : "Check again"}
      </Button>
      {answer !== null && (
        <div role="status" className="geometry-check-answer" data-worst={answer.worst}>
          <p className="geometry-check-line">{checkLine(answer)}</p>
          {answer.bodies.flatMap((b) =>
            b.findings
              .filter((f) => f.severity !== "info")
              .map((f, i) => (
                <p key={`${b.name}-${i}`} className="geometry-check-finding">
                  <strong>{b.name}</strong> {f.message}
                  {f.suggestion !== "" && <span className="muted"> {f.suggestion}</span>}
                </p>
              )),
          )}
        </div>
      )}
    </div>
  );
}
