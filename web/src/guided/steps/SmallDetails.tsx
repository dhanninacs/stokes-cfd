/**
 * "Find small details" on the Geometry card (ADR-0073): the holes, fillets, strips and edges of a body that would cost
 * cells, by kind, each with a size up to which it goes. A kind's name shows its details in the view; faces picked there
 * can be kept. What is there and the call that removes it are `geometry.details`' answer.
 */
import { useEffect, useRef, useState } from "react";
import { Eraser, ScanSearch } from "lucide-react";
import { Button } from "../../components/ui";
import { useStore } from "../../state/store";
import { countText, doneText, limitsOf, parseSize, readDetails, rowsOf, startSize, within, type DetailKind, type Details } from "./smallDetailsModel";

const ASK_EVERY_MS = 500;
/** About three minutes. */
const MAX_ASKS = 360;
/** As many as the server lists of a kind. */
const MOST = 200;

const pause = () => new Promise((done) => setTimeout(done, ASK_EVERY_MS));

export default function SmallDetails({ bodies, disabled }: { bodies: { id: string; name: string }[]; disabled: boolean }) {
  const execute = useStore((s) => s.execute);
  const [chosen, setChosen] = useState("");
  const [busy, setBusy] = useState(false);
  const [found, setFound] = useState<Details | null>(null);
  const [typed, setTyped] = useState<Record<string, string>>({});
  const [kept, setKept] = useState<number[]>([]);
  const [said, setSaid] = useState("");
  const body = bodies.find((b) => b.id === chosen)?.id ?? bodies[0]?.id ?? "";
  const pickedHere = useStore((s) => s.picked.faces[body]?.length ?? 0);
  const epoch = useRef(0);
  useEffect(() => {
    epoch.current += 1;
    setFound(null);
    setTyped({});
    setKept([]);
    return () => {
      epoch.current += 1;
    };
  }, [body]);

  const sizeOf = (kind: string): number => {
    const text = typed[kind];
    return text === undefined ? (found === null ? 0 : startSize(found, kind)) : (parseSize(text) ?? 0);
  };
  const held = new Set(kept);
  const going = (kind: DetailKind) => within(kind, sizeOf(kind.kind)).filter((d) => !d.faces.some((f) => held.has(f)));

  /** Ask until the search is done; null when the body changed meanwhile. */
  const ask = async (limits?: Record<string, string>): Promise<Record<string, unknown> | null> => {
    const mine = epoch.current;
    for (let tries = 0; tries < MAX_ASKS && epoch.current === mine; tries++) {
      const reply = (await execute("geometry.details", { part: body, most: MOST, ...(limits === undefined ? {} : { limits }) }, { quiet: true })) as Record<string, unknown>;
      if (reply.running !== true) return epoch.current === mine ? reply : null;
      await pause();
    }
    return null;
  };

  const search = async () => {
    setBusy(true);
    setSaid("");
    try {
      setFound(readDetails(await ask()));
    } catch {
      setFound(null); // `execute` said why
    } finally {
      setBusy(false);
    }
  };

  const remove = async () => {
    if (found === null) return;
    setBusy(true);
    try {
      const sizes = Object.fromEntries(rowsOf(found).filter((k) => k.removable && going(k).length > 0).map((k) => [k.kind, sizeOf(k.kind)]));
      const reply = await ask(limitsOf(sizes));
      const call = reply?.do as { command: string; params: { params: Record<string, unknown> } } | undefined;
      if (call === undefined) return;
      const own = Array.isArray(call.params.params.keep) ? call.params.params.keep : [];
      const params = kept.length === 0 ? call.params.params : { ...call.params.params, keep: [...own, { part: body, faces: kept }] };
      const made = (await execute(call.command, { ...call.params, params })) as { id?: string };
      for (let tries = 0; tries < MAX_ASKS && typeof made.id === "string"; tries++) {
        const info = (await execute("operation.info", { op: made.id }, { quiet: true })) as { status?: string };
        if (info.status === "ok" || info.status === "warning") {
          setSaid(doneText(info));
          break;
        }
        if (info.status === "failed") break; // its own message is out
        await pause();
      }
    } catch {
      // `execute` said why
    } finally {
      setBusy(false);
    }
  };

  const show = (kind: DetailKind) => {
    const items = kind.removable ? within(kind, sizeOf(kind.kind)) : kind.items;
    const faces = [...new Set((items.length > 0 ? items : kind.items.slice(0, 1)).flatMap((d) => d.faces))];
    if (faces.length > 0) useStore.getState().pickMany([{ part: body, faces }], "replace");
  };

  if (bodies.length === 0) return null;
  const rows = found === null ? [] : rowsOf(found);
  const total = rows.filter((k) => k.removable).reduce((n, k) => n + going(k).length, 0);
  return (
    <div className="geometry-check" data-ws="guided-small-details">
      {bodies.length > 1 && (
        <select className="field" aria-label="Body to look at" value={body} disabled={busy} onChange={(e) => setChosen(e.target.value)}>
          {bodies.map((b) => (
            <option key={b.id} value={b.id}>
              {b.name}
            </option>
          ))}
        </select>
      )}
      <Button disabled={disabled || busy} title="Holes, fillets, strips and edges that would cost cells" onClick={() => void search()}>
        <ScanSearch size={14} aria-hidden="true" />
        {busy ? "Working…" : "Find small details"}
      </Button>
      {said !== "" && (
        <p role="status" className="muted geometry-check-line">
          {said}
        </p>
      )}
      {found !== null && found.skipped !== "" && <p className="muted">{found.skipped}</p>}
      {found !== null && found.skipped === "" && rows.length === 0 && (
        <p role="status" className="muted">
          Nothing smaller than a cell
        </p>
      )}
      {rows.length > 0 && (
        <div className="small-details" role="status">
          {rows.map((kind) => (
            <div key={kind.kind} className="small-details-row" data-ws={`small-details-${kind.kind}`}>
              <button type="button" className="small-details-name no-drag" title={`Show them. Size: ${kind.sizeIs}`} onClick={() => show(kind)}>
                <span>{kind.label}</span>
                <span className="muted">{countText(kind)}</span>
              </button>
              {kind.removable && (
                <label className="fineness-entry">
                  <input
                    className="field mono"
                    inputMode="decimal"
                    spellCheck={false}
                    autoComplete="off"
                    aria-label={`${kind.label} up to, in millimetres`}
                    aria-invalid={typed[kind.kind] !== undefined && parseSize(typed[kind.kind]!) === null}
                    disabled={busy}
                    value={typed[kind.kind] ?? (sizeOf(kind.kind) > 0 ? String(Number((sizeOf(kind.kind) * 1000).toPrecision(3))) : "")}
                    placeholder="off"
                    onChange={(e) => setTyped((t) => ({ ...t, [kind.kind]: e.target.value }))}
                  />
                  <span className="muted">mm</span>
                </label>
              )}
            </div>
          ))}
          <div className="small-details-foot">
            <Button disabled={disabled || busy || total === 0} title="A step of its own, undone like any other" onClick={() => void remove()} data-ws="small-details-remove">
              <Eraser size={14} aria-hidden="true" />
              {total === 0 ? "Nothing to remove" : `Remove ${total}`}
            </Button>
            <Button disabled={busy || pickedHere === 0} title="Details with a face picked in the view stay" onClick={() => setKept([...new Set([...kept, ...(useStore.getState().picked.faces[body] ?? [])])])}>
              {kept.length === 0 ? "Keep picked" : `${kept.length} kept`}
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
