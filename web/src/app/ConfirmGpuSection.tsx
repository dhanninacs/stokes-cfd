/**
 * Settings > Compute: the Python Fast mode's Confirm solves in on the GPU (ADR-0050).
 *
 * CuPy, nvmath-python and NVIDIA cuDSS are the user's own install, never a Stokes dependency, so the user names a
 * Python that has them. `compute.set_confirm_python` runs a short import in it and stores it only when that works;
 * the refusal's words are shown under the field. Empty clears it, and Confirm then solves on the CPU.
 */
import { useEffect, useState } from "react";
import { CheckCircle2, Gauge, Loader2 } from "lucide-react";
import { useStore } from "../state/store";
import { Button } from "../components/ui";

export default function ConfirmGpuSection({ stored }: { stored: string }) {
  const execute = useStore((s) => s.execute);
  const [path, setPath] = useState(stored);
  const [saved, setSaved] = useState(stored);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);
  useEffect(() => {
    setPath(stored);
    setSaved(stored);
  }, [stored]);

  const save = () => {
    setBusy(true);
    setResult(null);
    execute("compute.set_confirm_python", { path: path.trim() })
      .then((reply) => {
        const r = (reply ?? {}) as { confirm_gpu_python?: string; ok?: boolean; detail?: string };
        setSaved(r.confirm_gpu_python ?? "");
        setResult({ ok: r.ok === true, text: r.ok === true ? `Ready: ${r.detail ?? ""}` : "Cleared: Confirm solves on the CPU" });
      })
      .catch((e: unknown) => setResult({ ok: false, text: e instanceof Error ? e.message : String(e) }))
      .finally(() => setBusy(false));
  };

  return (
    <section data-ws="settings-confirm-gpu">
      <h3 className="flex items-center gap-2 text-[12.5px] font-semibold">
        <Gauge size={13} aria-hidden="true" /> Fast mode Confirm on the GPU
      </h3>
      <p
        className="muted mt-0.5 text-[11.5px]"
        title="The python of an environment with CuPy and nvmath-python (NVIDIA cuDSS), which Stokes does not install. Without it Confirm solves on the CPU, which takes small lattices only."
      >
        A Python with CuPy and cuDSS
      </p>
      <div className="mt-1.5 flex items-center gap-2">
        <input
          className="field flex-1"
          aria-label="Python for Confirm on the GPU"
          placeholder="C:\path\to\venv\Scripts\python.exe"
          spellCheck={false}
          autoComplete="off"
          value={path}
          disabled={busy}
          onChange={(e) => setPath(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && save()}
          data-ws="settings-confirm-python"
        />
        <Button disabled={busy || path.trim() === saved} onClick={save} title="Check that it imports CuPy and nvmath and sees a GPU, then use it" data-ws="settings-confirm-save">
          {busy ? <Loader2 size={12} className="animate-spin" aria-hidden="true" /> : null}
          {busy ? "Checking…" : path.trim() === "" ? "Clear" : "Check and use"}
        </Button>
      </div>
      {result !== null && (
        <p className="mt-1 flex items-center gap-1 text-[11.5px]" style={{ color: result.ok ? "var(--success, var(--accent))" : "var(--danger)" }} role="status" data-ws="settings-confirm-result">
          {result.ok && <CheckCircle2 size={12} aria-hidden="true" />}
          {result.text}
        </p>
      )}
      {result === null && saved !== "" && (
        <p className="muted mt-1 text-[11.5px]" data-ws="settings-confirm-current">
          In use: {saved}
        </p>
      )}
    </section>
  );
}
