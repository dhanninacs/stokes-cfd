/**
 * The build ribbon's icons (ADR-0035), by tool id (`createEntries`' entry ids). A module of its own
 * so the tests read it in Node without the store. Icons are lucide's (ISC).
 */
import {
  Box,
  CircleDotDashed,
  Columns3,
  Expand,
  PenLine,
  PenTool,
  ArrowUpFromLine,
  CircleDot,
  PanelTopOpen,
  Blend,
  BoxSelect,
  CircleSlash,
  Combine,
  Cuboid,
  Droplets,
  Eraser,
  Waves,
  Pentagon,
  Plane,
  Grip,
  Layers2,
  Spool,
  Stamp,
  Slice,
  Spline,
  SquareRoundCorner,
  TestTube,
  Triangle,
  Waypoints,
  Scissors,
  SquareDashed,
  Circle,
  Cone,
  Cylinder,
  FlipHorizontal2,
  Globe,
  Grid3x3,
  Hexagon,
  Move3d,
  Package,
  Pill,
  RectangleHorizontal,
  Rotate3d,
  Scaling,
  SquareSplitHorizontal,
  SquaresIntersect,
  SquaresSubtract,
  SquaresUnite,
  Torus,
  type LucideIcon,
} from "lucide-react";

/** The icon of each tool, by entry id; a tool without one shows its label alone. */
export const TOOL_ICONS: Record<string, LucideIcon> = {
  "sketch-new": PenTool,
  "sketch-line": PenLine,
  "sketch-rectangle": RectangleHorizontal,
  "sketch-circle": Circle,
  "sketch-arc": Waypoints,
  "sketch-polygon": Hexagon,
  "sketch-spline": Spline,
  "shape-box": Box,
  "shape-rounded_box": Package,
  "shape-cylinder": Cylinder,
  "shape-cone": Cone,
  "shape-sphere": Globe,
  "shape-torus": Torus,
  "shape-capsule": Pill,
  "shape-half_space": SquareSplitHorizontal,
  "transform-translate": Move3d,
  "transform-rotate": Rotate3d,
  "transform-mirror": FlipHorizontal2,
  "transform-scale": Scaling,
  "combine-union": SquaresUnite,
  "combine-difference": SquaresSubtract,
  "combine-intersection": SquaresIntersect,
  "combine-split": Scissors,
  "pattern-linear": Columns3,
  "pattern-polar": CircleDotDashed,
  "modify-offset": Expand,
  "modify-shell": SquareDashed,
  "modify-lattice": Grid3x3,
  "solid-box": Box,
  "solid-cylinder": Cylinder,
  "solid-sphere": Globe,
  "solid-torus": Torus,
  "solid-prism": Pentagon,
  "solid-wing": Plane,
  "solid-coil": Spool,
  "solid-patch": Stamp,
  "pattern-grid": Grip,
  "fluid-volume": Droplets,
  "fluid-enclosure": BoxSelect,
  "fluid-remove": Eraser,
  "fluid-merge": Combine,
  "fluid-cap": CircleSlash,
  "combine-blend": Blend,
  "field-solid": Cuboid,
  "field-implicit": Waves,
  "solid-pipe": TestTube,
  "solid-transition": Triangle,
  "solid-fillet": SquareRoundCorner,
  "solid-chamfer": Slice,
  "solid-hole": CircleDot,
  "solid-push": ArrowUpFromLine,
  "solid-shell": PanelTopOpen,
  "solid-thicken": Layers2,
};


/**
 * The order the ribbon folds its groups into one button each when it does not fit (review finding
 * B10): the long Shape list first, the Sketch group last, since it is where a model starts.
 */
export const COLLAPSE_ORDER: readonly string[] = ["shape", "fluid", "feature", "modify", "pattern", "transform", "combine", "sketch"];
/** The order in Solid mode: shapes and features are the daily tools there, so whole-body tools fold first. */
export const SOLID_COLLAPSE_ORDER: readonly string[] = ["field", "pattern", "transform", "combine", "shape", "fluid", "modify", "sketch"];

/** The next group to fold, given the folded ones and the groups shown; null when every one is folded. */
export function nextToCollapse(collapsed: readonly string[], shown: readonly string[], order: readonly string[] = COLLAPSE_ORDER): string | null {
  return order.find((id) => shown.includes(id) && !collapsed.includes(id)) ?? null;
}

/** The ribbon's letters (review finding B10), by the tool entry or group whose tooltip names them. */
export const BUILD_KEYS: Readonly<Record<string, string>> = {
  "sketch-new": "build.sketch",
  "transform-translate": "build.move",
  combine: "build.combine",
};
