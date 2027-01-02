/** The way from a run to another computer: Settings > Compute, with one's own hosts and Stokes Cloud. */
import { writePref } from "../app/prefs";
import { useWorkspace } from "../workspace/store";
import "./runElsewhere.css";

export default function RunElsewhere() {
  const open = () => {
    writePref("settings.tab", "compute");
    useWorkspace.getState().setSettingsOpen(true);
  };
  return (
    <button type="button" className="run-elsewhere" onClick={open}>
      Run on another computer or on Stokes Cloud
    </button>
  );
}
