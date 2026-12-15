/** Save the open project's set-up as a template of the user's own (`template.save`), for another geometry. */
import { useState } from "react";
import { projectName } from "../components/NewProjectDialog";
import { FieldRow, FormDialog, TextInput } from "../panels/explore/formKit";
import { openDialog } from "../panels/explore/dialogHost";
import { useStore } from "../state/store";

function SaveTemplateDialog({ onClose }: { onClose: () => void }) {
  const [label, setLabel] = useState("");
  const [summary, setSummary] = useState("");
  return (
    <FormDialog
      title="Save set-up as template"
      submit="Save template"
      onClose={onClose}
      onSubmit={async () => {
        const name = projectName(label).slice(0, 64);
        if (name === "") throw new Error("Give the template a name.");
        await useStore.getState().execute("template.save", { name, label: label.trim(), summary: summary.trim() }, { silent: true });
        useStore.getState().pushToast("ok", `Saved ${label.trim()}. It is offered with the set-up templates.`);
      }}
    >
      <FieldRow label="Name" htmlFor="template-name" hint="Models, conditions and where they are, cell size and monitors are kept. The geometry and materials are not.">
        <TextInput id="template-name" value={label} onChange={setLabel} placeholder="Cooling channel" />
      </FieldRow>
      <FieldRow label="What it is for" htmlFor="template-summary" aside="optional">
        <TextInput id="template-summary" value={summary} onChange={setSummary} />
      </FieldRow>
    </FormDialog>
  );
}

export function openSaveTemplate(): void {
  openDialog((close) => <SaveTemplateDialog onClose={close} />);
}
