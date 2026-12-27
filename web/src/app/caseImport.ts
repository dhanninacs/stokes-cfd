/** What `case.import` answered, as one toast. Import rule: no React, no store. */
export interface CaseImportReply {
  node_id?: string;
  status?: string;
  refusals?: { file?: string; line?: number | null; why?: string }[];
}

const leaf = (folder: string): string => folder.replace(/[\\/]+$/, "").split(/[\\/]/).pop() ?? folder;

/**
 * `ok` is false only when nothing was added: a case with a step Stokes will not run is still in the project.
 * `over`: the project already had bodies, whose set-up the cards no longer show while the case is there.
 */
export function caseImportOutcome(reply: CaseImportReply, folder: string, over = false): { ok: boolean; text: string } {
  const name = leaf(folder);
  if (reply.status === "refused") {
    const first = reply.refusals?.[0];
    const where = first?.file === undefined ? "" : ` (${first.file}${first.line == null ? "" : `, line ${first.line}`})`;
    const why = first?.why ?? "a file in it is not allowed";
    return { ok: false, text: `${name} was not imported: ${why}${where}` };
  }
  if (reply.status === "needs_recipe") return { ok: true, text: `Imported ${name}. Its Allrun has a step Stokes cannot run: see the case's page` };
  return { ok: true, text: over ? `Imported ${name}. The steps now show the case; undo to go back to your own set-up` : `Imported ${name}` };
}
