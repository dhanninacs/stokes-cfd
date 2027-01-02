/**
 * Importing a Fluent, Nastran or CGNS mesh (ADR-0070): the parts come in like any geometry, and once they are there
 * the file's own zones become the boundaries and regions (`mesh.use_zones`), and the mesh the one to run on.
 */

type Execute = (method: string, params?: Record<string, unknown>, options?: { silent?: boolean }) => Promise<unknown>;

/** Whether a file is a mesh of cells, not a surface. */
export function isVolumeMesh(path: string): boolean {
  return /\.(msh|nas|bdf|cgns)$/i.test(path);
}

interface Zones {
  regions: unknown[];
  boundaries: unknown[];
  undecided: { name: string }[];
}

/** What the import brought, and what is left to choose. */
export function zonesLine(made: Zones): string {
  const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;
  const brought = `The mesh came with ${count(made.regions.length, "body", "bodies")} and ${count(made.boundaries.length, "boundary", "boundaries")}.`;
  const open = made.undecided.map((zone) => zone.name).join(", ");
  return open === "" ? `${brought} Add materials and the inlet values.` : `${brought} Choose a condition for ${open}.`;
}

/** The state of an import from a `geometry.info` or `geometry.import` reply. */
function stateOf(reply: unknown): string {
  const found = (reply as { import?: { status?: unknown } } | null)?.import?.status;
  return typeof found === "string" ? found : "missing";
}

/** Waits for the import `reply` started, then applies the file's zones. Null when the import did not finish. */
export async function applyImportedZones(execute: Execute, reply: unknown, pause: () => Promise<void>): Promise<string | null> {
  const id = (reply as { id?: unknown } | null)?.id;
  if (typeof id !== "string") return null;
  let state = stateOf(reply);
  while (state === "importing") {
    await pause();
    state = stateOf(await execute("geometry.info", { node: id }, { silent: true }));
  }
  if (state !== "ready") return null;
  return zonesLine((await execute("mesh.use_zones", { node: id })) as Zones);
}
