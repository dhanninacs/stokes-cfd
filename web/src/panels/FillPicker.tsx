import type { NodeSummary } from "../api/types";
import { meshOptionLabel } from "./meshControls";
import { startsFromSurface } from "./mesherKinds";

/** What fills the space inside the surface mesh (ADR-0072); nothing for a mesher that starts from a grid. */
const FILLS: readonly { value: string; tip: string }[] = [
  { value: "poly_hexcore", tip: "Even cubes in the middle, polyhedra round them and at the walls. A good first choice." },
  { value: "polyhedra", tip: "Polyhedra everywhere, for flows without a main direction." },
  { value: "hexcore", tip: "Cubes in the middle, tetrahedra round them. Tetrahedra read wall friction high." },
  { value: "hexahedra", tip: "Hexahedra square on the walls, cubes in the middle. The tetrahedra between read wall friction high. One size everywhere, one body." },
  { value: "tetrahedra", tip: "Tetrahedra everywhere. They read wall friction 3 to 6 % high in a slow pipe flow." },
];

interface Props {
  settings: NodeSummary | null;
  mesher: string;
  disabled: boolean;
  configure(values: Record<string, unknown>): void;
}

export default function FillPicker({ settings, mesher, disabled, configure }: Props) {
  if (!startsFromSurface(mesher)) return null;
  const own = settings?.params.volume_fill;
  const fill = typeof own === "string" ? own : FILLS[0].value;
  return (
    <label className="guided-field">
      <span>Fill with</span>
      <select
        className="field"
        aria-label="Fill with"
        title={FILLS.find((f) => f.value === fill)?.tip}
        disabled={disabled}
        value={fill}
        onChange={(e) => configure({ volume_fill: e.target.value })}
        data-ws="mesh-fill"
      >
        {FILLS.map((f) => (
          <option key={f.value} value={f.value} title={f.tip}>
            {meshOptionLabel("volume_fill", f.value)}
          </option>
        ))}
      </select>
    </label>
  );
}
