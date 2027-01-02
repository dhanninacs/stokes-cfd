"""The finer mesh settings: layer heights, automatic cell sizes, surface preparation and finishing
(ADR-0070).

## One record, empty while nothing is asked for

Every setting here is off by default. `controls_of` reads the ones that are on into one plain
record, which travels on the snapshot as ``controls``; a driver writes from it and
`stokes.mesh.basis` hashes it only when it is not empty. **A project that uses none of them keeps
the dictionaries, the steps and the basis it always had.**

## Which mesher reads what

* The layer heights: the cfMesh family writes all of them; snappyHexMesh takes a total thickness and
  a first height with a total.
* The automatic sizes: the cfMesh family (`automaticSizing` in `system/meshDict`).
* Marked edges, and remeshing or wrapping the surface first: the cfMesh family, which reads one
  joined surface.
* Improving the finished mesh and changing its cells: every mesher, as steps before `checkMesh`.

`refuse_unsupported` names a setting the chosen mesher cannot honour instead of dropping it.

## The program they need

They need StokesMesh, the open-source fork of cfMesh, and its `stokesmesh` tool (a separate GPL
program, driven through files and argv only). `programs_for` names what a host must have.

Standard library only: `stokes.model.schema` imports the specs through `stokes.mesh.model`.
"""

from __future__ import annotations

import math
from functools import lru_cache
from typing import TYPE_CHECKING, Any

from stokes.mesh.errors import MeshInvalid

if TYPE_CHECKING:
    from stokes.model.schema import ParamSpec

#: The separate program that inspects, repairs and converts meshes and surfaces.
TOOL = "stokesmesh"
#: The step that checks the mesh with it; OpenFOAM's own is called `checkMesh`.
CHECK_STEP = "check"

#: The extra ways of giving a layer's thickness, beside `final_ratio` and `first_height`.
THICKNESS_MODES: tuple[str, ...] = ("total", "first_and_total", "aspect_ratio")

LAYER_FITS: tuple[str, ...] = ("squeeze", "drop", "exact")
#: How much the evening-out of the layers may cost the mesh: the mesher's own rule undoes all of it
#: at the slightest rise in skewness.
LAYER_SMOOTHING: tuple[str, ...] = ("cautious", "limits", "off")
#: The limits `limits` takes when none is given: well inside what checkMesh and the solvers take.
SMOOTHING_SKEWNESS = 2.0
SMOOTHING_ANGLE = 65.0

#: What one wall may say about places narrower than a cell.
THIN_PLACES: tuple[str, ...] = ("follow", "keep", "remove")

#: What fills the space inside the surface mesh (`volume_fill`, ADR-0072).
VOLUME_FILLS: tuple[str, ...] = (
    "poly_hexcore",
    "polyhedra",
    "hexcore",
    "tetrahedra",
    "hexahedra",
)

#: Which program makes the tetrahedra every one of them begins with (`filler`).
FILLERS: tuple[str, ...] = ("automatic", "gmsh", "own")

SURFACE_STEPS: tuple[str, ...] = ("none", "remesh", "wrap", "pinch", "clean")
#: How the mesher that fills from a surface mesh treats a square box round everything.
OUTER_BOXES: tuple[str, ...] = ("cubes", "surface")
CELL_FINISHES: tuple[str, ...] = (
    "as_made",
    "standard_shapes",
    "hex_core",
    "tetrahedra",
    "all_hex",
)

#: What a wall says of the sharp edges inside it (`sharp_edges` on its boundary).
SHARP_EDGES: tuple[str, ...] = ("keep", "smooth")

#: Whether the cells' lines run along a flat boundary (`align_cells` on it).
ALIGN_CELLS: tuple[str, ...] = ("free", "along")

#: Whether the automatic sizes may change a boundary's cells (`auto_sizes` on it).
AUTO_SIZES: tuple[str, ...] = ("follow", "fixed")

#: What the curvature rule reads (`curvature_source`).
CURVATURE_SOURCES: tuple[str, ...] = ("triangles", "exact")

#: Where a preview stops (`stop_after`), and the mesher's own name for that step. The cells before
#: they are fitted show every size asked for in about a second; the fitted surface shows whether the
#: shape is caught; the first layer cells show where layers would grow.
STOPS: dict[str, str] = {
    "sizes": "templateGeneration",
    "surface": "edgeExtraction",
    "layers": "boundaryLayerGeneration",
}

#: The settings of `system/meshDict` and its surface, which only the cfMesh family reads.
_CFMESH_ONLY: dict[str, str] = {
    "curvature_angle": "cell size by curvature",
    "curvature_source": "curvature from the exact shape",
    "gap_cells": "cells across gaps",
    "part_gap_cells": "cells between bodies",
    "triangle_cells": "cell size by triangle",
    "keep_thin_passages": "keeping thin passages",
    "mark_edges": "marking sharp edges",
    "surface_step": "preparing the surface",
    "fitting": "how the mesh is fitted to the surface",
    "align_with": "lining cells up with a boundary",
    "layer_aspect_ratio": "layers by aspect ratio",
    "outer_layers": "a separate growth for the outer layers",
    "layer_fit": "dropping layers that do not fit, or an exact first height",
    "max_layer_step": "a limit on the layer step",
    "layer_exit_angle": "ending layers at narrow corners",
    "wall_layers": "a wall's own layer heights",
    "open_touching": "opening touching places",
    "thin_walls": "thin places by wall",
    "layer_smoothing": "a choice of layer smoothing",
    "stop_after": "a preview",
    "strict_features": "stopping at a lost feature",
}


def control_specs() -> tuple[ParamSpec, ...]:
    """The parameters `mesh_settings` gains, every one off by default."""
    from stokes.model.schema import ParamSpec, validate_number_between

    def length(name: str, label: str, doc: str) -> ParamSpec:
        return ParamSpec(name, "quantity", label=label, dimension="length", default=0.0, doc=doc)

    def place(name: str, label: str, doc: str) -> ParamSpec:
        zero = (0.0, 0.0, 0.0)
        return ParamSpec(name, "vector", label=label, dimension="length", default=zero, doc=doc)

    def number(name: str, label: str, low: float, high: float, doc: str) -> ParamSpec:
        return ParamSpec(
            name,
            "number",
            label=label,
            default=0.0,
            validate=validate_number_between(label.lower(), low, high),
            doc=doc,
        )

    def count(name: str, label: str, high: int, doc: str, default: int = 0) -> ParamSpec:
        return ParamSpec(
            name,
            "int",
            label=label,
            default=default,
            validate=validate_number_between(label.lower(), 0, high),
            doc=doc,
        )

    def switch(name: str, label: str, doc: str) -> ParamSpec:
        return ParamSpec(name, "bool", label=label, default=False, doc=doc)

    def choice(name: str, label: str, choices: tuple[str, ...], doc: str) -> ParamSpec:
        return ParamSpec(name, "enum", label=label, default=choices[0], choices=choices, doc=doc)

    return (
        # ------------------------------------------------------------------ automatic cell sizes
        number(
            "curvature_angle",
            "Curvature angle",
            0.0,
            90.0,
            "Degrees a curved wall may turn along one cell; smaller gives smaller cells. 0 is off.",
        ),
        choice(
            "curvature_source",
            "Curvature from",
            CURVATURE_SOURCES,
            "triangles: the surface as it is shown. exact: the CAD shape itself, which also "
            "catches bends its triangles cut across.",
        ),
        count("gap_cells", "Cells across gaps", 100, "Cells between facing walls. 0 is off."),
        count(
            "part_gap_cells",
            "Cells between bodies",
            100,
            "Cells between the walls of separate closed surfaces. 0 uses the cells across gaps.",
        ),
        number(
            "triangle_cells",
            "Cells per triangle edge",
            0.0,
            20.0,
            "Follow the size of the surface's own triangles: cells along each edge. 0 is off.",
        ),
        length(
            "smallest_size", "Smallest size", "No automatic cell is smaller. 0: base size / 16."
        ),
        length("largest_gap", "Largest gap", "Wider gaps keep their cell size. 0 is no limit."),
        length("sticky_gap", "Closed gap", "Narrower gaps count as closed and are not refined."),
        count("size_rows", "Rows per size", 20, "Rows of each cell size before the next.", 1),
        switch(
            "keep_thin_passages",
            "Keep thin passages",
            "Keep passages about one cell wide, which are lost otherwise.",
        ),
        # ------------------------------------------------------------------ surface
        switch("mark_edges", "Keep sharp edges", "Mark the edges sharper than the feature angle."),
        length(
            "shortest_edge",
            "Shortest sharp edge",
            "Joined sharp edges shorter than this in all are taken for dents. 0 keeps every one.",
        ),
        switch(
            "open_touching",
            "Open touching places",
            "Pieces of the part that touch along an edge or at a corner stay apart, instead of "
            "being joined by the cells there. Keeps thin passages too.",
        ),
        choice(
            "surface_step",
            "Prepare surface",
            SURFACE_STEPS,
            "none; remesh: even triangles before meshing; wrap: a closed surface around a leaky or "
            "overlapping one, with gaps covered; pinch: edges, steps and slivers smaller than the "
            "surface detail closed up, the rest left as it is; clean: cracks closed, small holes "
            "filled and loose pieces dropped, for a scan or an old STL.",
        ),
        length(
            "surface_step_size",
            "Surface detail",
            "Triangle size, 0: half the base size. Pinch: the largest detail closed up, 0: a tenth "
            "of the base size. Clean: points nearer than this become one, 0: a hundredth.",
        ),
        length(
            "clean_holes",
            "Fill holes up to",
            "Clean: openings up to this wide are filled. Keep it below the inlets' width.",
        ),
        length(
            "clean_pieces",
            "Drop pieces up to",
            "Clean: loose pieces up to this size across are left out.",
        ),
        length("wrap_gap", "Cover gaps up to", "Wrap: openings up to this width are covered."),
        place("wrap_centre", "Cover gaps around", "Wrap: the middle of the place below."),
        place(
            "wrap_size",
            "Only within",
            "Wrap: the size of the one place where gaps are covered, such as the wedge between a "
            "wheel and the ground. 0 covers them everywhere.",
        ),
        count(
            "fit_passes",
            "Fitting passes",
            100,
            "Smoothed moves towards the surface before the last one onto it. 0: the mesher's own.",
        ),
        number(
            "fit_step",
            "Fitting step",
            0.0,
            1.0,
            "Share of the way to the surface in each pass. 0 is 0.5.",
        ),
        number(
            "fit_move",
            "Largest move",
            0.0,
            10.0,
            "No point moves further than this share of a cell in one pass. 0 is no limit.",
        ),
        count(
            "fit_smoothing",
            "Smoothing on the surface",
            100,
            "Rounds of smoothing once the mesh is on the surface. 0: the mesher's own 5.",
        ),
        # ------------------------------------------------------------------ layers
        length("total_layer_thickness", "Total thickness", "Height of all layers together."),
        number(
            "layer_aspect_ratio",
            "First layer aspect ratio",
            0.0,
            10000.0,
            "Wall cell's width over its height, for the aspect_ratio layer mode.",
        ),
        count("outer_layers", "Outer layers", 50, "How many outer layers grow by their own ratio."),
        number(
            "outer_ratio",
            "Outer growth",
            0.0,
            5.0,
            "Growth of the outer layers. 0 grows them until they fill the space.",
        ),
        choice(
            "layer_fit",
            "Where layers do not fit",
            LAYER_FITS,
            "squeeze: all of them, thinner. drop: leave the outer ones out, keep the first height. "
            "exact: make room for them first, for the first height you asked for.",
        ),
        count(
            "max_layer_step", "Largest layer step", 50, "Layers neighbours may differ by. 0: any."
        ),
        number(
            "layer_exit_angle",
            "Layers end below angle",
            0.0,
            179.0,
            "No layers where two walls meet at a narrower angle, in degrees. 0 is off.",
        ),
        choice(
            "layer_smoothing",
            "Even out the layers",
            LAYER_SMOOTHING,
            "cautious: undone when the mesh gets worse at all, which is often; limits: kept while "
            "the mesh stays within the two limits; off.",
        ),
        number(
            "smoothing_skewness",
            "Skewness allowed",
            0.0,
            20.0,
            "Smoothing with limits: the largest skewness accepted. 0 is 2.",
        ),
        number(
            "smoothing_angle",
            "Angle allowed",
            0.0,
            90.0,
            "Smoothing with limits: the largest non-orthogonality accepted, in degrees. 0 is 65.",
        ),
        number(
            "layer_evenness",
            "Thickness change",
            0.0,
            0.99,
            "How much the layers may thicken over a distance; smaller is more even. 0 is 0.15.",
        ),
        number(
            "layer_gap_share",
            "Share of a narrow place",
            0.0,
            0.99,
            "How much of a narrow place the layers may fill. 0 is 0.3.",
        ),
        # ------------------------------------------------------------------ swept bodies
        count("sweep_layers", "Layers along the body", 10000, "0: as long as the base size."),
        number(
            "sweep_ratio",
            "Growth from the ends",
            0.0,
            3.0,
            "Swept: growth of the layers from both ends to the middle. 0 or 1 is even.",
        ),
        switch("sweep_thin", "Sweep the short way", "A few layers through a plate, not along it."),
        length(
            "along_size",
            "Longest cell along the body",
            "Structured, with one outline carried through: longer cells along it than across. 0: "
            "the base size.",
        ),
        # ------------------------------------------------------------------ filled (ADR-0072)
        choice(
            "volume_fill",
            "Fill with",
            VOLUME_FILLS,
            "poly_hexcore: cubes inside, polyhedra at the walls; polyhedra; hexcore: cubes inside, "
            "tetrahedra at the walls; tetrahedra; hexahedra: on the walls, cubes inside, "
            "tetrahedra between. In a slow pipe flow the three with tetrahedra gave 3 to 6 % too "
            "much friction at every size, polyhedra 0.1 %.",
        ),
        choice(
            "filler",
            "Tetrahedra from",
            FILLERS,
            "Which program makes the tetrahedra the cells begin as. automatic: Gmsh, and "
            "StokesMesh's own where Gmsh is missing or fails; gmsh; own: StokesMesh's own, on all "
            "cores set, which makes more cells. The last two need FoamWin win.30 or later.",
        ),
        number(
            "fill_growth",
            "Growth away from walls",
            0.0,
            1.0,
            "How much longer cells get per length away from a wall, up to the base size. 0 is 0.3.",
        ),
        choice(
            "outer_box",
            "Square outer box",
            OUTER_BOXES,
            "Of a flow round a body that touches no side of its box. cubes: right up to the box, "
            "with fewer and squarer cells; surface: the box gets a surface mesh like the body.",
        ),
        # ------------------------------------------------------------------ finishing
        switch(
            "improve_mesh",
            "Improve bad cells",
            "Move points near cells outside the quality limits until they are inside them.",
        ),
        choice(
            "cell_finish",
            "Cell shapes",
            CELL_FINISHES,
            "as_made; standard_shapes: no polyhedra; hex_core: tetrahedra near walls, hexahedra "
            "inside; tetrahedra; all_hex: hexahedra only.",
        ),
        choice(
            "stop_after",
            "Preview",
            ("finished", *STOPS),
            "Stop early to look: sizes (the cells before they are fitted), surface (fitted to the "
            "part, not improved) or layers. A preview cannot be solved.",
        ),
        switch(
            "join_bad_cells",
            "Join cells that stay bad",
            "With the repair of bad cells: a cell no moved point can mend, often in the layers, "
            "becomes part of a neighbour or is divided. Not for meshes with named sets of cells.",
        ),
        switch(
            "strict_features",
            "Stop at a lost feature",
            "Fail the mesh when a sharp edge or corner of the part is further from it than a tenth "
            "of the cells there, instead of only saying so.",
        ),
        switch(
            "separate_bodies",
            "Mesh each body on its own",
            "Several bodies (a flow and its solids): each gets its own mesh, cells and layers, "
            "coupled where they touch. cfMesh types; off meshes the domain body only.",
        ),
        switch(
            "shared_faces",
            "Share faces between bodies",
            "Several bodies: one mesh cut apart along their shared walls, so both sides have the "
            "same faces and points (shared topology). cfMesh types and the one that fills from a "
            "surface mesh; layers grow in the flow.",
        ),
        count("core_rows", "Rows round the core", 50, "Rows of cells between walls and cubes.", 3),
    )


#: A wall's own layer settings: the boundary's parameter, and the key it has in the record.
WALL_LAYERS: dict[str, str] = {
    "layer_first_height": "first",
    "layer_total_thickness": "total",
    "layer_growth": "ratio",
}


@lru_cache(maxsize=1)  # one set of validators, so that two registries hold equal types
def wall_layer_specs() -> tuple[ParamSpec, ...]:
    """What a wall may set apart from the rest of the mesh. **No default**, like the wall's own
    layer count: the absence is "as the mesh settings say"."""
    from stokes.model.schema import ParamSpec, validate_number_between

    return (
        ParamSpec(
            "layer_first_height",
            "quantity",
            label="First layer height",
            dimension="length",
            doc="This wall's first layer height; empty follows the mesh settings. Walls only.",
        ),
        ParamSpec(
            "layer_total_thickness",
            "quantity",
            label="Total layer thickness",
            dimension="length",
            doc="All of this wall's layers together; empty follows the mesh settings. Walls only.",
        ),
        ParamSpec(
            "layer_growth",
            "number",
            label="Layer growth",
            validate=validate_number_between("layer growth", 1.0, 5.0),
            doc="Growth from one layer to the next on this wall; empty follows the mesh settings.",
        ),
    )


def align_cells_spec() -> ParamSpec:
    """Whether the cells' lines run along a flat boundary (ADR-0070)."""
    from stokes.model.schema import ParamSpec

    return ParamSpec(
        "align_cells",
        "enum",
        label="Cells along this face",
        default=ALIGN_CELLS[0],
        choices=ALIGN_CELLS,
        doc="along: the grid is turned to this flat face and its longest side, so that a tilted "
        "part is cut into cubes and not at a slant. One boundary of a body; with separate_bodies "
        "each body can have its own. Hex-dominant (cfMesh).",
    )


def auto_sizes_spec() -> ParamSpec:
    """Whether the automatic cell sizes reach this boundary (ADR-0070)."""
    from stokes.model.schema import ParamSpec

    return ParamSpec(
        "auto_sizes",
        "enum",
        label="Automatic sizes",
        default=AUTO_SIZES[0],
        choices=AUTO_SIZES,
        doc="With a rule on (curvature, gaps, triangles). follow: it may make the cells here "
        "smaller; fixed: they keep this boundary's own size. cfMesh types.",
    )


def sharp_edges_spec() -> ParamSpec:
    """Whether the sharp edges inside a wall are corners of the part (ADR-0070)."""
    from stokes.model.schema import ParamSpec

    return ParamSpec(
        "sharp_edges",
        "enum",
        label="Sharp edges",
        default=SHARP_EDGES[0],
        choices=SHARP_EDGES,
        doc="With Keep sharp edges on. keep: those inside this wall too; smooth: none of them, for "
        "a cast or scanned face. Its border with other walls stays. cfMesh types.",
    )


def thin_places_spec() -> ParamSpec:
    """What a wall says about places narrower than a cell (ADR-0070)."""
    from stokes.model.schema import ParamSpec

    return ParamSpec(
        "thin_places",
        "enum",
        label="Thin places",
        default=THIN_PLACES[0],
        choices=THIN_PLACES,
        doc="Passages along this wall narrower than a cell. follow: as the mesh settings say; "
        "keep: cells there even so; remove: none, even where the rest are kept. cfMesh types.",
    )


class _Reader:
    """Reads the settings node's unwrapped parameters, checking ranges again: a project file skips
    the hooks that check them on the way in."""

    def __init__(self, own: dict[str, Any]) -> None:
        self.own = own
        self.base = float(own.get("base_size") or 0.0)

    def number(self, name: str, high: float) -> float:
        raw = self.own.get(name)
        value = 0.0 if raw is None or raw == "" else float(raw)
        if not math.isfinite(value) or not 0.0 <= value <= high:
            raise MeshInvalid(
                f"{name.replace('_', ' ')} must be between 0 and {high:g}; got {value!r}",
                details={"code": "mesh.invalid", "parameter": name},
            )
        return value

    def word(self, name: str, choices: tuple[str, ...]) -> str:
        value = str(self.own.get(name) or choices[0])
        if value not in choices:
            raise MeshInvalid(
                f"{name.replace('_', ' ')} is one of {', '.join(choices)}; got {value!r}",
                details={"code": "mesh.invalid", "parameter": name},
            )
        return value

    def three(self, name: str) -> list[float]:
        """Three lengths; zeros when they are not set."""
        raw = [getattr(v, "value", v) for v in self.own.get(name) or (0.0, 0.0, 0.0)]
        numbers = [float(v) for v in raw if isinstance(v, (int, float)) and math.isfinite(v)]
        if len(raw) != 3 or len(numbers) != 3:
            raise MeshInvalid(
                f"{name.replace('_', ' ')} is three lengths: x, y and z",
                details={"code": "mesh.invalid", "parameter": name},
            )
        return numbers

    def on(self, name: str) -> dict[str, Any]:
        return {name: True} if self.own.get(name) is True else {}


def controls_of(own: dict[str, Any]) -> dict[str, Any]:
    """The settings that are on, as plain SI numbers and words. Empty when none is.

    ``own`` is the settings node's unwrapped parameters.
    """
    read = _Reader(own)
    return {
        **_sizes(read),
        **read.on("keep_thin_passages"),
        **read.on("open_touching"),
        **_edges(read),
        **_surface(read),
        **_fitting(read),
        **_layers(read),
        **_sweep(read),
        **_structured(read),
        **_fill(read),
        **read.on("improve_mesh"),
        **(read.on("join_bad_cells") if own.get("improve_mesh") is True else {}),
        **read.on("strict_features"),
        **_stop(read),
        **_finish(read),
    }


def _sizes(read: _Reader) -> dict[str, Any]:
    """The automatic cell sizes. The limits on them count only while a rule is on."""
    rules = {
        "curvature_angle": read.number("curvature_angle", 90.0),
        "triangle_cells": read.number("triangle_cells", 20.0),
        "gap_cells": int(read.number("gap_cells", 100)),
        "part_gap_cells": int(read.number("part_gap_cells", 100)),
    }
    out: dict[str, Any] = {name: value for name, value in rules.items() if value}
    if not out:
        return {}
    smallest = read.number("smallest_size", 1e6) or read.base / 16.0
    if 0.0 < read.base <= smallest:
        raise MeshInvalid(
            "the smallest size must be below the base size, or no cell can get smaller",
            details={"code": "mesh.invalid", "parameter": "smallest_size"},
        )
    out["smallest_size"] = smallest
    source = read.word("curvature_source", CURVATURE_SOURCES)
    if "curvature_angle" in out and source == "exact":
        out["curvature_source"] = source
    out["size_rows"] = int(read.number("size_rows", 20))
    gaps = {name: read.number(name, 1e6) for name in ("largest_gap", "sticky_gap")}
    return out | {name: value for name, value in gaps.items() if value}


def _edges(read: _Reader) -> dict[str, Any]:
    """Marking the sharp edges, and the length below which a group of them is a dent."""
    out: dict[str, Any] = read.on("mark_edges")
    if out and (shortest := read.number("shortest_edge", 1e6)):
        out["shortest_edge"] = shortest
    return out


def _surface(read: _Reader) -> dict[str, Any]:
    step = read.word("surface_step", SURFACE_STEPS)
    if step == "none":
        return {}
    share = {"pinch": 0.1, "clean": 0.01}.get(step, 0.5)
    out: dict[str, Any] = {
        "surface_step": step,
        "surface_step_size": read.number("surface_step_size", 1e6) or share * read.base,
    }
    if step == "wrap":
        out["wrap_gap"] = read.number("wrap_gap", 1e6)
        centre, size = read.three("wrap_centre"), read.three("wrap_size")
        if any(size):
            if min(size) <= 0.0:
                raise MeshInvalid(
                    "the place where gaps are covered needs three sizes above zero",
                    details={"code": "mesh.invalid", "parameter": "wrap_size"},
                )
            half = [0.5 * s for s in size]
            low = [c - h for c, h in zip(centre, half, strict=True)]
            out["wrap_box"] = [*low, *(c + h for c, h in zip(centre, half, strict=True))]
    if step == "clean":
        for name in ("clean_holes", "clean_pieces"):
            if up_to := read.number(name, 1e6):
                out[name] = up_to
    return out


def _fitting(read: _Reader) -> dict[str, Any]:
    """How the outer points go to the surface, in the words of `surfaceFitting`."""
    found = {
        "passes": int(read.number("fit_passes", 100)),
        "step": read.number("fit_step", 1.0),
        "largestMove": read.number("fit_move", 10.0),
        "smoothing": int(read.number("fit_smoothing", 100)),
    }
    found = {name: value for name, value in found.items() if value}
    return {"fitting": found} if found else {}


def _layers(read: _Reader) -> dict[str, Any]:
    out: dict[str, Any] = {}
    mode = str(read.own.get("layer_mode") or "")
    if mode in THICKNESS_MODES:
        out["layer_mode"] = mode
    if mode in ("total", "first_and_total"):
        out["total_layer_thickness"] = read.number("total_layer_thickness", 1e3)
    if mode == "aspect_ratio":
        out["layer_aspect_ratio"] = read.number("layer_aspect_ratio", 1e4)
    if outer := int(read.number("outer_layers", 50)):
        out["outer_layers"] = outer
        out["outer_ratio"] = read.number("outer_ratio", 5.0)
    if (fit := read.word("layer_fit", LAYER_FITS)) != "squeeze":
        out["layer_fit"] = fit
    if layer_step := int(read.number("max_layer_step", 50)):
        out["max_layer_step"] = layer_step
    if angle := read.number("layer_exit_angle", 179.0):
        out["layer_exit_angle"] = angle
    smoothing = read.word("layer_smoothing", LAYER_SMOOTHING)
    if smoothing != "cautious":
        out["layer_smoothing"] = {"way": smoothing}
    if smoothing == "limits":
        limits = {
            "skewness": read.number("smoothing_skewness", 20.0) or SMOOTHING_SKEWNESS,
            "angle": read.number("smoothing_angle", 90.0) or SMOOTHING_ANGLE,
            "evenness": read.number("layer_evenness", 0.99),
            "gap_share": read.number("layer_gap_share", 0.99),
        }
        out["layer_smoothing"] |= {name: value for name, value in limits.items() if value}
    return out


def _structured(read: _Reader) -> dict[str, Any]:
    """Always there for the structured type, which only StokesMesh makes."""
    if read.own.get("mesher") != "structured":
        return {}
    return {"structured": {"along": read.number("along_size", 1e6)}}


def _fill(read: _Reader) -> dict[str, Any]:
    """Always there for the type that fills from a surface mesh, and never for another."""
    if read.own.get("mesher") != "filled":
        return {}
    way = read.word("volume_fill", VOLUME_FILLS)
    out: dict[str, Any] = {"with": way}
    if way in ("poly_hexcore", "hexcore") and read.word("outer_box", OUTER_BOXES) == "surface":
        out["outer_box"] = "surface"
    if (filler := read.word("filler", FILLERS)) != "automatic":
        out["filler"] = filler
    if growth := read.number("fill_growth", 1.0):
        out["growth"] = growth
    if way in ("poly_hexcore", "hexcore", "hexahedra"):
        out["rows"] = max(1, int(read.number("core_rows", 50)))
    return {"fill": out}


def _sweep(read: _Reader) -> dict[str, Any]:
    """Always there for the swept type, which only StokesMesh makes, and never for another."""
    if read.own.get("mesher") != "swept":
        return {}
    if read.own.get("two_d") == "planar":
        from stokes.mesh.two_d import from_settings

        two = from_settings(read.own)
        across = "" if two is None else "xyz"[two.normal]
        return {"sweep": {"layers": 1, "ratio": 1.0, "thin": False, "flat": across}}
    return {
        "sweep": {
            "layers": int(read.number("sweep_layers", 10000)),
            "ratio": read.number("sweep_ratio", 3.0) or 1.0,
            "thin": read.own.get("sweep_thin") is True,
        }
    }


def _stop(read: _Reader) -> dict[str, Any]:
    stop = read.word("stop_after", ("finished", *STOPS))
    return {} if stop == "finished" else {"stop_after": stop}


def _finish(read: _Reader) -> dict[str, Any]:
    finish = read.word("cell_finish", CELL_FINISHES)
    if finish == "as_made":
        return {}
    if finish == "hex_core":
        return {"cell_finish": finish, "core_rows": max(1, int(read.number("core_rows", 50)))}
    return {"cell_finish": finish}


def refuse_unsupported(mesher: str, controls: dict[str, Any], two_d: bool = False) -> None:
    """Refuse a setting the chosen mesher cannot honour, naming it and what can."""
    from stokes.mesh.model import CFMESH_MESHERS

    if mesher == "filled":
        _refuse_for_fill(controls)
        return
    if mesher not in CFMESH_MESHERS:
        named = [what for name, what in _CFMESH_ONLY.items() if name in controls]
        mode = controls.get("layer_mode")
        if mode == "aspect_ratio" and mesher == "snappy":
            named.append(_CFMESH_ONLY["layer_aspect_ratio"])
        elif mode is not None and mesher != "snappy" and "layers by aspect ratio" not in named:
            named.append("layers by total thickness")
        if named:
            raise MeshInvalid(
                f"{mesher} has no setting for {', '.join(dict.fromkeys(named))}. Choose "
                "hex-dominant, tetrahedral or polyhedral (cfMesh), or switch it off",
                details={"code": "mesh.control_unsupported", "mesher": mesher, "settings": named},
            )
    finish = controls.get("cell_finish")
    if two_d and finish is not None:
        raise MeshInvalid(
            "a 2D mesh keeps the cells it was made with: set the cell shapes back to as made",
            details={"code": "mesh.control_unsupported", "settings": ["cell_finish"]},
        )
    outline = [
        _CFMESH_ONLY[name]
        for name in ("mark_edges", "surface_step", "fitting", "stop_after", "strict_features")
        if name in controls
    ]
    if mesher == "swept" and outline:
        raise MeshInvalid(
            "a swept mesh is made from the body's exact outline: switch "
            f"{' and '.join(outline)} off",
            details={"code": "mesh.control_unsupported", "settings": outline},
        )
    if mesher == "structured":
        kept = {"structured", "layer_mode", "total_layer_thickness", "layer_aspect_ratio"}
        named = [what for name, what in _CFMESH_ONLY.items() if name in {*controls} - kept]
        named += ["other cell shapes"] if finish is not None else []
        if named:
            raise MeshInvalid(
                f"a structured mesh is one regular grid, so it has no {', '.join(named)}. Switch "
                "that off, or choose hex-dominant",
                details={"code": "mesh.control_unsupported", "mesher": mesher, "settings": named},
            )
    if mesher not in ("cfmesh", "structured") and "align_with" in controls:
        raise MeshInvalid(
            "cells are lined up with a boundary by the hex-dominant mesher only; choose it, or "
            "set the boundary's cells back to free",
            details={"code": "mesh.control_unsupported", "settings": ["align_cells"]},
        )
    if mesher == "polyhex" and controls.get("mark_edges"):
        # The dual makes its own cells at the edges; the marks would be spent on a mesh it replaces.
        raise MeshInvalid(
            "poly-hexcore finds its own sharp edges; switch Keep sharp edges off",
            details={"code": "mesh.control_unsupported", "settings": ["mark_edges"]},
        )


#: What the type that fills from a surface mesh reads. Its triangles are even, keep the sharp edges
#: and are repaired at the end in any case, so asking for that as well changes nothing.
_FILL_READS = frozenset(
    {
        "curvature_angle",
        "mark_edges",
        "surface_step",
        "layer_mode",
        "total_layer_thickness",
        "layer_aspect_ratio",
    }
)


def _refuse_for_fill(controls: dict[str, Any]) -> None:
    named = [w for name, w in _CFMESH_ONLY.items() if name in controls and name not in _FILL_READS]
    if controls.get("stop_after") == "surface":
        named.remove(_CFMESH_ONLY["stop_after"])
    elif "stop_after" in controls:
        named[named.index(_CFMESH_ONLY["stop_after"])] = "a preview other than the surface mesh"
    if "shortest_edge" in controls:
        named.append("leaving out short sharp edges")
    if "sizes_from" in controls and "curvature_source" not in controls:
        named.append("cell sizes along edges or from a run")
    if "cell_finish" in controls:
        named.append("other cell shapes (Fill with has them)")
    if named:
        raise MeshInvalid(
            f"filling from the surface mesh has no setting for {', '.join(dict.fromkeys(named))}. "
            "Switch that off, or choose hex-dominant (cfMesh)",
            details={"code": "mesh.control_unsupported", "mesher": "filled", "settings": named},
        )


def programs_for(mesher: str, controls: dict[str, Any]) -> tuple[str, ...]:
    """The programs a host needs for these settings beyond the mesher's own.

    **The tool stands for the whole StokesMesh release**: a cfMesh that is older reads a dictionary
    with these words in it and leaves them out without a word.
    """
    from stokes.mesh.model import CFMESH_MESHERS

    finishing = any(
        name in controls
        for name in ("improve_mesh", "cell_finish", "edits", "periodic", "strict_features")
    )
    from_surface = mesher == "filled"
    programs = (
        [TOOL] if finishing or from_surface or (controls and mesher in CFMESH_MESHERS) else []
    )
    if controls.get("mark_edges") and not from_surface:
        programs.append("surfaceFeatureEdges")
    return tuple(programs)


def number_text(value: float) -> str:
    """A number as a dictionary and the agent's argument patterns take it: plain decimals."""
    text = f"{value:.9f}".rstrip("0").rstrip(".")
    return text or "0"


#: The surface turned so that one boundary faces along an axis (`align_with`).
ALIGNED_FILE = "constant/geometry/aligned.stl"


def turned_here(snap: Any) -> bool:
    """Whether Stokes turns the part itself (`stokes.mesh.turned`) and not the program: something
    is placed about it by coordinates."""
    controls = getattr(snap, "controls", None) or {}
    regions = getattr(snap, "refinement_regions", ()) or ()
    placed = "sizes_from" in controls or any(r["shape"] != "near" for r in regions)
    return placed and "align_with" in controls


def surface_steps(
    controls: dict[str, Any], snap: Any, surface: str, marked: str
) -> list[dict[str, Any]]:
    """The steps that prepare the joined surface before the mesher reads it."""
    steps: list[dict[str, Any]] = []
    step = controls.get("surface_step")
    size = number_text(float(controls.get("surface_step_size", 0.0)))
    if step == "wrap":
        inside = ",".join(number_text(float(x)) for x in snap.inside_point)
        gap = number_text(float(controls.get("wrap_gap", 0.0)))
        argv = [TOOL, "surface-wrap", surface, "-o", surface, "--size", size, "--gap", gap]
        argv += ["--inside", inside]
        if box := controls.get("wrap_box"):
            corners = (box[:3], box[3:])
            argv += ["--box", *(",".join(number_text(x) for x in corner) for corner in corners)]
        steps.append({"name": "wrapSurface", "argv": argv, "timeout_s": 3600})
    elif step == "clean":
        argv = [TOOL, "surface-clean", surface, "-o", surface, "--merge", size]
        for name, option in (("clean_holes", "--holes"), ("clean_pieces", "--pieces")):
            if name in controls:
                argv += [option, number_text(float(controls[name]))]
        steps.append({"name": "cleanSurface", "argv": argv, "timeout_s": 1800})
    elif step == "remesh":
        angle = number_text(float(getattr(snap, "feature_angle", 30.0) or 30.0))
        argv = [TOOL, "surface-remesh", surface, "-o", surface, "--length", size, "--angle", angle]
        steps.append({"name": "remeshSurface", "argv": argv, "timeout_s": 3600})
    elif step == "pinch":
        angle = number_text(float(getattr(snap, "feature_angle", 30.0) or 30.0))
        argv = [TOOL, "surface-pinch", surface, "-o", surface, "--size", size, "--angle", angle]
        steps.append({"name": "pinchSurface", "argv": argv, "timeout_s": 3600})
    if along := controls.get("align_with"):
        # In a file of its own: what is compared with the finished mesh stays where the part is
        argv = [TOOL, "surface-align", surface, "-o", ALIGNED_FILE, "--patch", str(along)]
        if not turned_here(snap):  # else it is staged, turned
            steps.append({"name": "alignSurface", "argv": argv, "timeout_s": 900})
        surface = ALIGNED_FILE
    if controls.get("mark_edges"):
        angle = number_text(float(getattr(snap, "feature_angle", 30.0) or 30.0))
        argv = ["surfaceFeatureEdges", surface, marked, "-angle", angle]
        if smooth := controls.get("smooth_walls"):
            argv += ["-smooth", ",".join(smooth)]
        if shortest := controls.get("shortest_edge"):
            argv += ["-shortest", number_text(float(shortest))]
        steps.append({"name": "markEdges", "argv": argv, "timeout_s": 900})
    return steps


def _refuse_named_faces(controls: dict[str, Any], snap: Any) -> None:
    """Named sets of cells or faces hold numbers, which cells that are joined or remade lose."""
    remade = {
        "cell_finish": "Cell shapes back to as made",
        "join_bad_cells": "Join cells that stay bad off",
    }
    asked = [name for name in remade if name in controls]
    marked = [r["name"] for r in controls.get("edits", []) if r["kind"] == "mark" and not r["tag"]]
    if not asked:
        return
    if marked:
        held = f"the marked faces {marked[0]!r}"
    elif "join_bad_cells" in asked and (
        getattr(snap, "inner_zones", None) or getattr(snap, "zones", None)
    ):
        asked, held = ["join_bad_cells"], "this mesh's named sets of cells"
    else:
        return
    raise MeshInvalid(
        f"{held} would be lost: switch {remade[asked[0]]}",
        details={"code": "mesh.control_unsupported", "settings": asked},
    )


def finish_steps(controls: dict[str, Any], snap: Any) -> list[dict[str, Any]]:
    """The steps that change the finished mesh, before `checkMesh` looks at it.

    A plate is cut, a boundary moved and a place mended first, so that the cells there are improved
    with the rest; copies and extensions come last, so that every copy is of the improved mesh, and
    so do repairs by hand, which are made where the improved mesh was seen to be bad.
    """
    from stokes.mesh.edits import edit_steps
    from stokes.mesh.periodic import pair_steps

    if "stop_after" in controls:
        return []  # a preview is looked at as the mesher left it

    edits = edit_steps(controls.get("edits", []))
    early = ("cut-plane", "open-faces", "refill", "morph", "insert")
    first = [step for step in edits if step["argv"][1] in early]
    _refuse_named_faces(controls, snap)
    steps = list(first)
    finish = controls.get("cell_finish")
    if finish is not None:
        argv = [TOOL, "convert", "."]
        if finish == "hex_core":
            counts = {n: int(c) for n, c in (getattr(snap, "layer_counts", None) or {}).items()}
            walls = [str(s.region or s.name) for s in getattr(snap, "surfaces", ())]
            if not walls:
                raise MeshInvalid(
                    "a hexahedral core needs a mesher that follows the part's surfaces",
                    details={"code": "mesh.control_unsupported", "settings": ["cell_finish"]},
                )
            rows = str(int(controls.get("core_rows", 3)))
            argv += ["--hex-core", "--walls", ",".join(walls), "--rows", rows]
            argv += ["--layers", str(max(counts.values(), default=0))]
        else:
            argv.append("--" + str(finish).replace("_", "-"))
        steps.append({"name": "convertCells", "argv": argv, "timeout_s": 3600})
    if controls.get("improve_mesh") and "fill" not in controls:  # which repairs its own
        # A little inside the limits checkMesh is judged by, so that what is improved also passes
        angle = number_text(0.95 * float(snap.max_non_ortho))
        skew = number_text(0.9 * float(snap.max_skewness))
        argv = [TOOL, "improve", ".", "--non-orthogonality", angle, "--skewness", skew]
        if controls.get("join_bad_cells"):
            argv.append("--join")
        steps.append({"name": "improveMesh", "argv": argv, "timeout_s": 3600})
    steps += [step for step in edits if step not in first]
    steps += pair_steps(controls.get("periodic", []))
    if controls.get("strict_features"):
        angle = number_text(float(getattr(snap, "feature_angle", 30.0) or 30.0))
        argv = [TOOL, "fit-check", ".", "--surface", "constant/geometry/domain.stl"]
        argv += ["--angle", angle, "--within", "0.1", "--stop"]
        steps.insert(0, {"name": "fitCheck", "argv": argv, "timeout_s": 900})
    return steps


def with_check(steps: list[dict[str, Any]], cores: int) -> list[dict[str, Any]]:
    """The steps with StokesMesh's own mesh check in the place of OpenFOAM's `checkMesh`.

    It prints the same report, so the same parser reads it. **Only for a host that has it**
    (`mesh_check` in its record): the drivers write `checkMesh`, which every host has.
    """
    argv = [TOOL, "check", ".", "--cores", str(max(1, cores))]
    if any(step["argv"][1:2] == ["fill-bodies"] for step in steps):
        argv.append("--regions-apart")  # a shared wall is one to the solver, not a face inside
    return [
        {**step, "name": CHECK_STEP, "argv": argv} if step["name"] == "checkMesh" else step
        for step in steps
    ]


def with_finish(steps: list[dict[str, Any]], snap: Any) -> list[dict[str, Any]]:
    """A driver's steps with the finishing ones put before the quality check."""
    controls = dict(getattr(snap, "controls", None) or {})
    if getattr(snap, "apart", ()):
        return steps  # each body's own, before it is put away (`drivers.cfmesh`)
    if TOOL not in programs_for(str(snap.mesher), controls):
        return steps
    # **First, so that a host without StokesMesh says so at once** and not after a long mesh.
    first = {"name": "checkTools", "argv": [TOOL, "--version"], "timeout_s": 60}
    at = next((i for i, step in enumerate(steps) if step["name"] == "checkMesh"), len(steps))
    if "solution" in controls:
        from stokes.mesh.adapt import solution_step

        steps, at = [solution_step(controls["solution"]), *steps], at + 1
    return [first, *steps[:at], *finish_steps(controls, snap), *steps[at:]]
