/** Following the assistant (ADR-0056): which step of the set-up a command belongs to, so the app shows the
 * stage, the step card and the output tab of what the agent is doing - meshing, solving, reading results -
 * as a person working through the set-up would see them. Pure, so it is tested on its own. */
import type { GuidedStepId } from "../guided/guidedModel";
import type { DrawerTab } from "../state/store";

/** The step a command works in; null for commands that belong to none (reads of the whole case). */
export function stepForCommand(command: string): GuidedStepId | null {
  const [area, verb = ""] = command.split(".", 2);
  switch (area) {
    case "geometry":
    case "tag":
    case "operation":
    case "implicit":
      return "geometry";
    case "region":
    case "material":
    case "species":
      return "fluid";
    case "boundary":
      return "boundaries";
    case "mesh":
      return "mesh";
    case "solve":
      return "run";
    case "run":
      // Fields, traces and probes are results; starting, watching and stopping a run is the Run step.
      return ["fields", "streamlines", "vectors", "iso_surface", "probe", "report", "time"].includes(verb) ? "results" : "run";
    case "results":
    case "view":
      return verb === "save" || verb === "show" || area === "results" ? "results" : null;
    case "shape":
    case "study":
      return "optimise";
    default:
      return null;
  }
}

/** The output tab to bring forward for a command that starts a long job; null for the others. */
export function drawerForCommand(command: string): DrawerTab | null {
  if (command === "run.start" || command === "run.resume") return "residuals";
  if (command === "mesh.generate") return "log";
  return null;
}
