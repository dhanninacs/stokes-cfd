import { useState } from "react";
import { Loader2 } from "lucide-react";
import { Button } from "../components/ui";
import { useStore } from "../state/store";
import "../panels/SettingsFields.css";
import { hostCheckLine, readHostCheck, readUsage, usageLine, type HostCheck, type HostUsage } from "./hostCheckModel";

/**
 * Check a host on demand (`host.check`) and say what it can run, with each missing piece and its fix;
 * optionally what it has been used for (`host.usage`). Nothing is asked until the button is pressed:
 * a check connects and can take a minute on a remote host.
 */
export default function HostReadiness({ host, label = "Check" }: { host: string; label?: string }) {
  const execute = useStore((s) => s.execute);
  const [busy, setBusy] = useState(false);
  const [check, setCheck] = useState<HostCheck | null>(null);
  const [usage, setUsage] = useState<HostUsage | null>(null);
  const [problem, setProblem] = useState("");
  const [open, setOpen] = useState(false);

  const run = async () => {
    setBusy(true);
    setProblem("");
    try {
      const found = readHostCheck(await execute("host.check", { host, connect: true }, { silent: true }));
      setCheck(found);
      setOpen(found !== null && found.missing.length > 0);
      // Usage is a nicety: an older agent has no record, and that is not worth an error line.
      const used = await execute("host.usage", { host }, { silent: true }).catch(() => null);
      setUsage(readUsage(used));
    } catch (error) {
      setCheck(null);
      setProblem(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="host-readiness" data-ws="host-readiness">
      <div className="flex items-center gap-2">
        <Button variant="ghost" className="ws-small" disabled={busy} onClick={() => void run()} title={`Ask ${host} whether it can mesh and solve, and which GPU engines it has`}>
          {busy ? <Loader2 size={12} className="spin" /> : null}
          {busy ? "Checking…" : check === null ? label : "Check again"}
        </Button>
        {check !== null && (
          <button type="button" className="host-readiness__line" data-ready={check.ready || undefined} aria-expanded={open} onClick={() => setOpen(!open)} disabled={check.missing.length === 0}>
            {hostCheckLine(check)}
            {check.missing.length > 0 ? ` · ${check.missing.length} to fix` : ""}
          </button>
        )}
      </div>
      {check !== null && open && (
        <ul className="host-readiness__missing">
          {check.missing.map((m) => (
            <li key={m.id + m.what}>
              <span>{m.what}</span>
              {m.fix !== "" && <span className="muted">{m.fix}</span>}
            </li>
          ))}
        </ul>
      )}
      {check !== null && check.engines.length > 0 && <p className="muted host-readiness__note">GPU engines here: {check.engines.join(", ")}</p>}
      {usage !== null && <p className="muted host-readiness__note">{usageLine(usage)}</p>}
      {problem !== "" && (
        <p className="host-readiness__note" style={{ color: "var(--danger)" }} role="alert">
          {problem}
        </p>
      )}
    </div>
  );
}
