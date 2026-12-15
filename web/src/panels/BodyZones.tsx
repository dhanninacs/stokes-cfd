/**
 * Heat, porous and rotating zones on bodies: the list, and "Add to a body". Guided's Fluid card shows it; Full mode
 * has the same zones as tree rows under their region, each with the same form on its page.
 *
 * Where a body lies (a region of its own, or a volume inside the fluid) and whether a zone can run are the server's
 * answers; an add it refuses shows the sentence here.
 */
import { useRef, useState } from "react";
import { ChevronRight, Plus, X } from "lucide-react";
import { Menu, type MenuItemSpec } from "../components/Menu";
import { Note } from "../components/Note";
import { Button, IconButton } from "../components/ui";
import { useStore } from "../state/store";
import ZoneForm from "./ZoneForm";
import { useZones } from "./useZones";
import { ZONE_KINDS, zoneBodies, zoneSummary } from "./zonesModel";

export default function BodyZones({ bodies }: { bodies: readonly { id: string; name: string; role: string }[] }) {
  const execute = useStore((s) => s.execute);
  const refresh = useStore((s) => s.refresh);
  const connected = useStore((s) => s.connected);
  const { zones, error: listError } = useZones("");
  const [openId, setOpenId] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const anchor = useRef<HTMLButtonElement>(null);

  const run = async (method: string, params: Record<string, unknown>) => {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const reply = await execute(method, params, { silent: true });
      await refresh();
      if (method === "zone.create" && typeof reply === "object" && reply !== null && "id" in reply) setOpenId(String(reply.id));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const picked = menuOpen ? Object.keys(useStore.getState().picked.faces) : [];
  const targets = menuOpen ? zoneBodies(bodies, picked) : [];
  const items: MenuItemSpec[] = ZONE_KINDS.flatMap(({ kind, label, tip }): MenuItemSpec[] => [
    { type: "heading", id: kind, label },
    ...targets.map((body) => ({ id: `${kind}-${body.id}`, label: `${label}: ${body.name}`, description: tip, onSelect: () => void run("zone.create", { kind, body: body.id }) })),
  ]);

  return (
    <div className="refine-regions" data-ws="body-zones">
      {zones.map((zone) => (
        <section key={zone.id} className="results-section" data-open={openId === zone.id} data-ws={`zone-${zone.name}`}>
          <div className="results-section-head">
            <button type="button" className="results-section-toggle no-drag" aria-expanded={openId === zone.id} onClick={() => setOpenId((id) => (id === zone.id ? "" : zone.id))}>
              <ChevronRight size={13} className="results-section-chevron" aria-hidden="true" />
              <span className="results-section-title">{zone.name}</span>
              <span className="results-section-summary">{zoneSummary(zone)}</span>
            </button>
            <IconButton label={`Delete ${zone.name}`} disabled={busy} onClick={() => void run("zone.delete", { zone: zone.id })}>
              <X size={13} aria-hidden="true" />
            </IconButton>
          </div>
          {zone.problem !== "" && openId !== zone.id && <Note tip={zone.problem}>Not ready to run</Note>}
          {openId === zone.id && (
            <div className="results-section-body">
              <ZoneForm zone={zone} disabled={busy} />
            </div>
          )}
        </section>
      ))}
      <Button
        disabled={busy || !connected}
        aria-haspopup="menu"
        aria-expanded={menuOpen}
        title="Heat made in a body, a resistance to flow, or a rotating part"
        ref={anchor}
        onClick={() => setMenuOpen((o) => !o)}
        data-ws="zone-add"
      >
        <Plus size={13} aria-hidden="true" /> Add to a body
      </Button>
      <Menu open={menuOpen} anchor={anchor} returnFocus={anchor} onClose={() => setMenuOpen(false)} items={items} label="Add to a body" />
      {(error || listError) !== "" && (
        <p role="alert" className="task-warning-text" data-ws="zone-error">
          {error || listError}
        </p>
      )}
    </div>
  );
}
