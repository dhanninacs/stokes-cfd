/** The words of the flow-regime readout, from the numbers of `solve.flow_regime`. No physics: text only. */
import { prettyDisplay } from "../util/units";

export interface FlowRegimeInlet {
  boundary: string;
  name: string;
  /** Why the numbers are missing, or "". */
  reason: string;
  reynolds?: number;
  regime?: string;
  note?: string;
  prandtl?: number | null;
  mach?: number | null;
  grashof?: number;
  richardson?: number;
  convection?: string;
  buoyancy?: { reason: string };
  displays: Record<string, string>;
  first_layer?: { y_plus: number; first_height: number; display: string }[];
}

export interface FlowRegimeAnswer {
  inlets: FlowRegimeInlet[];
  model: string;
  regime: string | null;
  suggestion: string;
  suggested_model: string | null;
  agrees: boolean | null;
  thresholds: { laminar_below: number; turbulent_above: number; source: string };
  compressible: boolean;
}

/** Three figures, whole above a thousand: "19,960", "6.97", "1.28e+6". */
export function figure(value: number): string {
  if (Math.abs(value) >= 1e6) return value.toExponential(2);
  if (Math.abs(value) >= 1000) return Math.round(value).toLocaleString("en-GB");
  return String(Number(value.toPrecision(3)));
}

/** One inlet in a line: "inlet: Re 19,960 · Pr 6.97 · Ma 0.29", or why there is none. */
export function inletLine(inlet: FlowRegimeInlet): string {
  if (inlet.reynolds === undefined) return `${inlet.name}: ${inlet.reason}`;
  const parts = [`Re ${figure(inlet.reynolds)}`];
  if (inlet.prandtl != null) parts.push(`Pr ${figure(inlet.prandtl)}`);
  if (inlet.mach != null) parts.push(`Ma ${figure(inlet.mach)}`);
  if (inlet.grashof !== undefined) parts.push(`Gr ${figure(inlet.grashof)}`);
  if (inlet.richardson !== undefined) parts.push(`Ri ${figure(inlet.richardson)} (${inlet.convection ?? ""} convection)`);
  return `${inlet.name}: ${parts.join(" · ")}`;
}

/** What the line rests on: the speed, the hydraulic diameter, and any note. */
export function inletTip(inlet: FlowRegimeInlet): string {
  const { speed, hydraulic_diameter: diameter } = inlet.displays;
  const parts: string[] = [];
  if (speed !== undefined) parts.push(`Mean speed ${prettyDisplay(speed)}`);
  if (diameter !== undefined) parts.push(`hydraulic diameter ${prettyDisplay(diameter)} (4 × area over the wetted edge)`);
  if (inlet.note) parts.push(inlet.note);
  if (inlet.buoyancy?.reason) parts.push(inlet.buoyancy.reason);
  return parts.join("; ");
}

export function modelWord(model: string): string {
  return model === "kOmegaSST" ? "k-ω SST" : model === "laminar" ? "Laminar" : model;
}
