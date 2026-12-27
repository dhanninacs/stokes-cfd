/**
 * Asks for the volume mesh at the section plane and hands it to the scene (`meshCut.ts`).
 *
 * Active while a section is on and the mesh is what the view shows: the Mesh stage, or "Mesh with cells"
 * anywhere. A move of the plane is debounced, and a new mesh is cut again where the plane stands. The first cut
 * of a large mesh answers `cutting` (the host is reading the mesh) and is asked again until it is in. Leaving
 * those conditions takes the cut away. With the cells coloured by type the plain cut is drawn first, since it is there
 * sooner, and asked for again with the types: a host that cannot say them leaves the plain one. Nothing here is a project command: `mesh.section` reads.
 */
import type { StokesClient } from "../api/client";
import { activeResultOf } from "../state/meshPatches";
import { useStore, type StokesState } from "../state/store";
import { readMeshCut, wantedCut, type MeshCut } from "./meshCut";

export type MeshSectionScene = { setMeshCut(cut: MeshCut | null): void };

const DEBOUNCE_MS = 250;
const POLL_MS = 1000;
const POLL_LIMIT = 300;

/** Which mesh the cut is of: a new mesh, or the same one finishing, is a new question. */
export function meshStamp(tree: StokesState["tree"]): string {
  const result = activeResultOf(tree);
  return result === null ? "" : `${result.id}:${String(result.params.job ?? "")}:${String(result.params.state ?? "")}`;
}

export class MeshSectionController {
  private readonly unsubscribe: () => void;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private seq = 0;
  private key = "";

  constructor(
    private readonly client: StokesClient,
    private readonly scene: MeshSectionScene,
  ) {
    this.unsubscribe = useStore.subscribe((state, previous) => {
      if (state.section !== previous.section || state.stage !== previous.stage || state.meshDisplay !== previous.meshDisplay || state.tree !== previous.tree || state.cellColours !== previous.cellColours) this.sync(state);
    });
    this.sync(useStore.getState());
  }

  private sync(state: StokesState): void {
    const wanted = wantedCut(state);
    const key = wanted === null ? "" : `${wanted.axis}:${wanted.offset}:${state.section?.invert === true}:${state.cellColours}:${meshStamp(state.tree)}`;
    if (key === this.key) return;
    this.key = key;
    if (wanted === null) {
      this.seq += 1;
      if (this.timer !== null) clearTimeout(this.timer);
      this.timer = null;
      this.show(null);
      return;
    }
    this.schedule(wanted);
  }

  private schedule(wanted: { axis: "x" | "y" | "z"; offset: number }): void {
    if (this.timer !== null) clearTimeout(this.timer);
    const mine = ++this.seq;
    this.timer = setTimeout(() => {
      this.timer = null;
      void this.ask(wanted, mine, 0);
    }, DEBOUNCE_MS);
  }

  private show(cut: MeshCut | null): void {
    this.scene.setMeshCut(cut);
    const counts = cut?.types?.counts ?? null;
    if (useStore.getState().cellCounts !== counts) useStore.setState({ cellCounts: counts });
  }

  private async ask(wanted: { axis: "x" | "y" | "z"; offset: number }, mine: number, tries: number, typed = false): Promise<void> {
    let raw: unknown;
    try {
      raw = await this.client.call("mesh.section", { axis: wanted.axis, offset: wanted.offset, ...(typed ? { by_type: true } : {}) });
    } catch {
      if (mine === this.seq && !typed) this.show(null);
      return;
    }
    if (mine !== this.seq) return;
    const state = typeof raw === "object" && raw !== null ? (raw as { state?: unknown }).state : null;
    if (state === "cutting" && tries < POLL_LIMIT) {
      this.timer = setTimeout(() => {
        this.timer = null;
        void this.ask(wanted, mine, tries + 1, typed);
      }, POLL_MS);
      return;
    }
    const cut = readMeshCut(raw);
    if (typed && cut === null) return;
    const more = !typed && cut !== null && cut.triangles.length > 0 && (useStore.getState().cellColours ?? (cut.names.length > 1 ? "region" : "type")) === "type";
    // On a move of the plane the types usually follow at once: the first drawing would only flicker
    if (!more || useStore.getState().cellCounts === null) this.show(cut);
    if (more) await this.ask(wanted, mine, 0, true);
  }

  dispose(): void {
    this.seq += 1;
    if (this.timer !== null) clearTimeout(this.timer);
    this.unsubscribe();
  }
}
