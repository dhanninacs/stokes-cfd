/**
 * Duplicate a project (`project.duplicate`): with everything it has, or its set-up alone, from the Project menu (the
 * open one, unsaved changes included) or from a card of the start screen. The duplicate joins the recent projects;
 * the open project stays open.
 */
import { useState } from "react";
import { Segmented } from "../components/ui";
import { nameProblem, projectName } from "../components/NewProjectDialog";
import { FieldRow, FormDialog, TextInput } from "../panels/explore/formKit";
import { openDialog } from "../panels/explore/dialogHost";
import { useStore } from "../state/store";

type Content = "everything" | "setup";

const HINTS: Record<Content, string> = {
  everything: "Meshes, runs, results and studies come along.",
  setup: "The case alone: no mesh, no runs, empty design tables.",
};

function DuplicateDialog({ name, source, onDone, onClose }: { name: string; source: string | null; onDone?: () => void; onClose: () => void }) {
  const [typed, setTyped] = useState(`${name}_copy`);
  const [content, setContent] = useState<Content>("everything");
  return (
    <FormDialog
      title={`Duplicate ${name}`}
      submit="Duplicate"
      onClose={onClose}
      onSubmit={async () => {
        const made = projectName(typed);
        const problem = nameProblem(made);
        if (problem !== null) throw new Error(problem);
        const reply = (await useStore.getState().execute("project.duplicate", { name: made, content, ...(source !== null ? { source } : {}) }, { silent: true })) as { path: string };
        useStore.getState().pushToast("ok", `Duplicated to ${reply.path}`);
        onDone?.();
      }}
    >
      <FieldRow label="Name" htmlFor="duplicate-name" hint="It goes in the same folder.">
        <TextInput id="duplicate-name" value={typed} onChange={setTyped} />
      </FieldRow>
      <FieldRow label="With" hint={HINTS[content]}>
        <Segmented
          label="What to duplicate"
          value={content}
          onChange={setContent}
          options={[
            { value: "everything", label: "Everything" },
            { value: "setup", label: "Set-up only" },
          ]}
        />
      </FieldRow>
    </FormDialog>
  );
}

/** `source` is a project's folder, or null for the open one. */
export function openDuplicate(name: string, source: string | null, onDone?: () => void): void {
  openDialog((close) => <DuplicateDialog name={name} source={source} onDone={onDone} onClose={close} />);
}
