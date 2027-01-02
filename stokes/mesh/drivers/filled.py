"""A surface mesh first, then the volume filled from it (ADR-0072).

## What this driver offers

Every other mesher here starts from a grid and fits it to the part. This one makes even triangles on
the part's surface, keeps them as the mesh's outside, and fills the space between:

===============  ==================================================================
`volume_fill`    cells it makes
===============  ==================================================================
`poly_hexcore`   cubes inside, polyhedra between them and the walls
`polyhedra`      polyhedra
`hexcore`        cubes inside, tetrahedra between them and the walls
`tetrahedra`     tetrahedra
`hexahedra`      hexahedra on the walls, cubes inside, tetrahedra between the two
===============  ==================================================================

Layers grow from the walls of the surface mesh, with an exact first height. They slide along the
openings, which need not be flat, and get thinner or run out where there is no room.

## Several bodies

With `shared_faces` a flow and its solids are filled together: their surfaces are joined with one
sheet of triangles where two of them touch, and each body is filled from its own part, so both sides
of a wall have the same faces. A boundary is then named with its body, `body/boundary`.

## Separate programs, through files only

`stokesmesh` (GPL, the project's own StokesMesh) makes the surface mesh and the volume mesh, and
runs `gmsh` (GPL) for the tetrahedra. Stokes starts `stokesmesh` with an argument list and reads the
`polyMesh` it writes.

## Sizes

A boundary's own size is the length of its triangles. The base size is the largest cube inside. The
lengths grow away from a finer boundary, on the surface and inward, at the rate `fill_growth`.

A refinement (a box, a ball, a cylinder, or the space near a boundary) is the largest size inside
it, for the triangles there as well as the cells, and sizes grow away from it at the same rate. The
word for it, `--finer`, is in FoamWin from win.26 on.

## Purity

Like every driver this runs nothing and touches no disk: a snapshot in, case files and steps out.
"""

from __future__ import annotations

import dataclasses
import functools
import math
import re
from typing import Any

from stokes.compile.parallel import checked_cores
from stokes.mesh.controls import TOOL, number_text, surface_steps
from stokes.mesh.errors import MeshInvalid

#: Bumped when any emitted text or argument changes; it enters the mesh basis.
DRIVER_VERSION = "filled/3"  # 3: only openings that meet a wall with layers are as fine as it

#: The meshers this driver serves, and the programs they launch.
MESHERS: tuple[str, ...] = ("filled",)
PROGRAMS: tuple[str, ...] = (TOOL, "gmsh")

#: The part's surface as staged, and the surface mesh made of it.
SURFACE_FILE = "constant/geometry/domain.stl"
FILLED_FILE = "constant/geometry/filled.stl"

#: `volume_fill` -> the tool's word.
FILLS: dict[str, str] = {
    "poly_hexcore": "poly-hexcore",
    "polyhedra": "polyhedra",
    "hexcore": "hexcore",
    "tetrahedra": "tetrahedra",
    "hexahedra": "hexahedra",
}

#: Where the openings a wrap covered go, as in the cfMesh family.
COVERED = "unassigned"

#: How fast sizes grow away from a wall when the setting is 0.
GROWTH = 0.3

TIMEOUT_S = 3600

_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")


def write(snap: Any) -> dict[str, str]:
    """`system/controlDict` and the part's joined surface."""
    from stokes.mesh.drivers.blockmesh import _control_dict

    _validate(snap)
    files = {"system/controlDict": _control_dict()}
    if not snap.apart:
        files.update(snap.stl_files)
        return files
    from stokes.mesh.apart import surface_file

    for zone, body in zip(snap.zones, snap.apart, strict=True):
        files[surface_file(zone.name)] = body.stl_files[SURFACE_FILE]
    return files


def steps(snap: Any) -> list[dict[str, Any]]:
    """The surface mesh, a look at it, the volume, then `checkMesh`."""
    own = dict(snap.controls.get("fill") or {})
    growth = number_text(float(own.get("growth") or GROWTH))
    way = str(own.get("with") or "poly_hexcore")
    check = {"name": "checkMesh", "argv": ["checkMesh"], "timeout_s": 600, "parse": "checkMesh"}
    if snap.apart:
        argv = [TOOL, "fill-bodies", ".", "--regions", ",".join(z.name for z in snap.zones)]
        argv += [*_lengths(snap, growth), *_fill(snap, way, growth, own)]
        # The name the regions' order is read under
        several = {"name": "splitMeshRegions", "argv": argv, "timeout_s": TIMEOUT_S}
        first = {"name": "checkTools", "argv": [TOOL, "--version"], "timeout_s": 60}
        return [first, several | {"parse": "splitMeshRegions"}, check]
    run = [s for s in surface_steps(snap.controls, snap, SURFACE_FILE, "") if s["name"] in _FIRST]
    run += [
        {
            "name": "remeshSurface",
            "argv": [
                *(TOOL, "surface-remesh", SURFACE_FILE, "-o", FILLED_FILE),
                *_lengths(snap, growth),
            ],
            "timeout_s": TIMEOUT_S,
        },
        {
            "name": "checkSurface",
            "argv": [TOOL, "surface-check", FILLED_FILE],
            "timeout_s": TIMEOUT_S,
            "parse": "surfaceCheck",
        },
        {
            "name": "fillVolume",
            "argv": [
                *(TOOL, "fill", ".", "--surface", FILLED_FILE),
                *_fill(snap, way, growth, own),
            ],
            "timeout_s": TIMEOUT_S,
        },
        check,
    ]
    return run


#: The steps before the surface mesh that make sense here: it is remeshed in any case.
_FIRST = ("wrapSurface", "pinchSurface", "cleanSurface")


def _boundaries(snap: Any) -> list[tuple[str, Any, int]]:  # Any: the drivers' Surface
    """Every boundary: what the tool calls it, itself, and how many layers it asks for."""
    if not snap.apart:
        return [(str(s.name), s, int(snap.layer_counts.get(s.name, 0))) for s in snap.surfaces]
    return [
        (f"{zone.name}/{s.name}", s, int(body.layer_counts.get(s.name, 0)))
        for zone, body in zip(snap.zones, snap.apart, strict=True)
        for s in body.surfaces
    ]


def _box(snap: Any) -> tuple[str, ...]:
    """The sides of a square box round everything, when the cubes are to go right up to it: not with
    layers on one of them, which need its surface."""
    own = dict(snap.controls.get("fill") or {})
    sides = tuple(getattr(snap, "outer_box", ()) or ())
    cubes = str(own.get("with") or "poly_hexcore") in ("poly_hexcore", "hexcore")
    if snap.apart or not cubes or own.get("outer_box") == "surface":
        return ()
    if any(n > 0 and name in sides for name, _, n in _boundaries(snap)):
        return ()
    # Wrapped, cut or cleaned surfaces are no longer the ones that were looked at
    return () if snap.controls.get("surface_step") else sides


def _meetings(snap: Any) -> dict[str, set[str]] | None:
    """For every boundary, the ones it has a corner in common with; None when the triangles do not
    say."""
    parts = [(f"{z.name}/", b) for z, b in zip(snap.zones, snap.apart, strict=True)]
    found: dict[str, set[str]] = {}
    for prefix, body in parts if snap.apart else [("", snap)]:
        corners = _corners(str(body.stl_files.get(SURFACE_FILE, "")))
        names = [str(s.name) for s in body.surfaces]
        if any(name not in corners for name in names):
            return None
        for name in names:
            found[prefix + name] = {
                prefix + other for other in names if not corners[name].isdisjoint(corners[other])
            }
    return found


@functools.lru_cache(maxsize=4)
def _corners(text: str) -> dict[str, frozenset[str]]:
    """Each solid's corners, as written: one tessellation writes a shared corner the same twice."""
    found: dict[str, set[str]] = {}
    current: set[str] = set()
    for line in text.splitlines():
        word, _, rest = line.strip().partition(" ")
        if word == "solid":
            current = found.setdefault(rest.strip(), set())
        elif word == "vertex":
            current.add(rest)
    return {name: frozenset(points) for name, points in found.items()}


def _angle(snap: Any) -> str:
    return number_text(float(getattr(snap, "feature_angle", 30.0) or 30.0))


def _lengths(snap: Any, growth: str) -> list[str]:
    """Even triangles, each boundary with its own length."""
    base = float(snap.base_size)
    lengths = {name: float(s.requested) or base for name, s, _ in _boundaries(snap)}
    box = _box(snap)  # its triangles are not used, so they are as large as they come
    lengths |= dict.fromkeys(box, max(base, *lengths.values()))
    # Layers end on the openings. With larger triangles there than on the walls the mesher leaves
    # flat cells at the rim (2026-12-27), so an opening is no coarser than the finest such wall it
    # meets. A tunnel's inlet does not meet the ball in it: as fine as the ball, the two ends of
    # one tunnel took 524,000 triangles (2027-01-01).
    layered = [name for name, _, n in _boundaries(snap) if n > 0]
    if layered:
        meets = _meetings(snap)
        for name, surface, _ in _boundaries(snap):
            if str(surface.patch_type) != "wall" and name not in box:
                beside = [lengths[w] for w in layered if meets is None or w in meets[name]]
                lengths[name] = min([lengths[name], *beside])
    longest = max(lengths.values())
    if (snap.controls.get("fill") or {}).get("with") == "hexahedra":
        return ["--length", number_text(longest), "--angle", _angle(snap), "--quads"]
    argv = ["--length", number_text(longest), "--angle", _angle(snap)]
    if bend := snap.controls.get("curvature_angle"):
        smallest = float(snap.controls["smallest_size"])
        argv += ["--bend", number_text(float(bend)), "--shortest", number_text(smallest)]
    finer = [(name, size) for name, size in lengths.items() if size < longest * (1.0 - 1e-9)]
    places = _places(snap)
    if finer or places:
        argv += ["--growth", growth]
    for name, size in finer:
        argv += ["--on", name, number_text(size)]
    return argv + places


def _places(snap: Any) -> list[str]:
    """The refinements in the tool's words. One that asks for no less than the base size changes
    nothing and is left out; the precheck says so."""

    def numbers(*values: Any) -> str:
        return ",".join(number_text(float(v)) for v in values)

    argv: list[str] = []
    for region in snap.refinement_regions:
        size, shape = float(region["size"]), region["shape"]
        if size >= float(snap.base_size):
            continue
        if shape == "near":
            # With several bodies a boundary's name alone means it on every body that has it
            where = f"near:{region['surface']},{numbers(region['distance'])}"
        elif shape == "box":
            where = f"box:{numbers(*region['min'], *region['max'])}"
        elif shape == "sphere":
            where = f"ball:{numbers(*region['centre'], region['radius'])}"
        else:  # a radius of 0 is the cells along a line, which are as wide as they are large
            radius = float(region["radius"]) or 0.5 * size
            where = f"cylinder:{numbers(*region['point1'], *region['point2'], radius)}"
        argv += ["--finer", where, number_text(size)]
    return argv


def _fill(snap: Any, way: str, growth: str, own: dict[str, Any]) -> list[str]:
    argv: list[str] = []
    for option, kind in (("--walls", "wall"), ("--symmetry", "symmetry")):
        named = [name for name, s, _ in _boundaries(snap) if str(s.patch_type) == kind]
        if named:
            argv += [option, ",".join(named)]
    if snap.controls.get("surface_step") == "wrap":
        argv += ["--cover", COVERED]
    if snap.controls.get("stop_after") == "surface":
        return [*argv, "--only-surface"]
    argv += ["--with", FILLS[way], *_layers(snap)]
    if box := _box(snap):
        argv += ["--square", ",".join(box)]
    if not snap.apart:  # one program makes both meshes of several bodies, and was told already
        argv += _places(snap)
    argv += ["--largest", number_text(float(snap.base_size)), "--growth", growth]
    argv += ["--rows", str(int(own.get("rows") or 2)), "--cores", str(checked_cores(snap.cores))]
    # A little inside the limits checkMesh is judged by, so that what is repaired also passes
    argv += ["--non-orthogonality", number_text(0.95 * float(snap.max_non_ortho))]
    argv += ["--skewness", number_text(0.9 * float(snap.max_skewness))]
    return [*argv, "--filler", str(own["filler"])] if own.get("filler") else argv


def _layers(snap: Any) -> list[str]:
    """Layers on the walls that ask for them; one count and one first height for all of these."""
    layered = [(s, n) for _, s, n in _boundaries(snap) if n > 0]
    if not layered:
        return []
    count = max(n for _, n in layered)
    settings = dict(snap.layer_settings or {})
    ratio = float(settings.get("expansion_ratio", 1.2))
    mode = str(snap.controls.get("layer_mode") or settings.get("mode") or "final_ratio")
    first = float(settings.get("first_layer_height", 0.0) or 0.0)
    total = float(snap.controls.get("total_layer_thickness", 0.0) or 0.0)
    # The triangles of the finest wall with layers: what a height given as a share is a share of
    wide = min(float(s.requested) or snap.base_size for s, _ in layered)
    rows = sum(ratio**k for k in range(count))
    if mode == "total":
        first = total / rows
    elif mode == "aspect_ratio":
        first = wide / float(snap.controls["layer_aspect_ratio"])
    elif mode not in ("first_height", "first_and_total") or first <= 0.0:
        first = float(settings.get("final_ratio", 0.3)) * wide / ratio ** (count - 1)
    argv = ["--layers", str(count), "--first", number_text(first), "--ratio", number_text(ratio)]
    if mode == "first_and_total":
        argv += ["--thickness", number_text(total)]
    bare = [name for name, s, n in _boundaries(snap) if s.patch_type == "wall" and n <= 0]
    return [*argv, "--bare", ",".join(bare)] if bare else argv


def cell_count(snap: Any) -> int:
    """The cubes of the base size the part's box would hold: an order of magnitude."""
    from stokes.mesh.drivers.cfmesh import cell_count as count

    return count(snap)


def patch_types(snap: Any) -> dict[str, str]:
    """Patch name -> boundary type: the tag names."""
    return {str(s.region or s.name): str(s.patch_type) for s in snap.surfaces}


def validate(snap: Any) -> None:
    """The writer's refusals without writing, for the precheck."""
    _validate(snap)


def _validate(snap: Any) -> None:
    """Refuse what this mesher would mesh wrongly or not at all, naming the reason."""
    from stokes.mesh.drivers.snappy import _validate_layers

    def refuse(message: str, **details: Any) -> MeshInvalid:
        return MeshInvalid(message, details={"code": "mesh.invalid", "mesher": "filled", **details})

    try:
        checked_cores(snap.cores)
    except (TypeError, ValueError) as exc:
        raise refuse(str(exc), cores=snap.cores) from exc
    if (snap.controls.get("fill") or {}).get("with") == "hexahedra":
        _one_size(snap)
    if snap.apart:
        if snap.controls.get("surface_step"):
            raise refuse(
                "several bodies that share their faces are filled from their surfaces as they are: "
                "switch the surface repair off, or repair the bodies in the CAD model"
            )
        for body in snap.apart:
            _validate(dataclasses.replace(body, cores=snap.cores, controls=snap.controls))
        _one_count({n for _, _, n in _boundaries(snap) if n > 0})
        return
    if not snap.surfaces or SURFACE_FILE not in snap.stl_files:
        raise refuse("no surface to mesh: the part's closed surface is needed")
    base = float(snap.base_size)
    if not math.isfinite(base) or base <= 0.0:
        raise refuse(f"the base size must be a positive length; got {base!r}")
    for surface in snap.surfaces:
        if not _NAME.fullmatch(str(surface.name)):
            raise refuse(
                f"the boundary {surface.name!r} cannot be a patch name: use letters, digits and "
                "underscores, starting with a letter",
                surface=str(surface.name),
            )
        if str(surface.patch_type) not in ("wall", "patch", "symmetry"):
            raise refuse(
                f"the boundary {surface.name!r} is of type {surface.patch_type!r}, which this "
                "mesher does not write; choose hex-dominant (cfMesh)",
                surface=str(surface.name),
            )
    _validate_layers(snap)
    _one_count({int(n) for n in snap.layer_counts.values() if int(n) > 0})


def _one_size(snap: Any) -> None:
    """Hexahedra stand on squares, which have one size all over one body."""
    why = ""
    if snap.apart:
        why = "bodies that share their faces cannot have squares on them"
    elif snap.controls.get("curvature_angle"):
        why = "their squares have one size, so cells cannot follow the curvature"
    elif snap.refinement_regions:
        why = "their squares have one size, so they cannot be refined in one place"
    elif len({float(s.requested) or float(snap.base_size) for s in snap.surfaces}) > 1:
        why = "their squares have one size: give every boundary the same"
    if why:
        raise MeshInvalid(
            f"hexahedra from the walls: {why}. Or fill with cubes and polyhedra",
            details={"code": "mesh.control_unsupported", "settings": ["volume_fill"]},
        )


def _one_count(counts: set[int]) -> None:
    if len(counts) > 1:
        raise MeshInvalid(
            "filling from the surface mesh grows the same number of layers on every wall that has "
            f"any; these ask for {', '.join(str(n) for n in sorted(counts))}. Give them one count, "
            "or 0 for none",
            details={"code": "mesh.layers_unsupported", "mesher": "filled"},
        )
