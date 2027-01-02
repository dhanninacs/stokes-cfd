"""The cfMesh family and the poly-hexcore dual: four volume-fill types from one surface (ADR-0032).

## What this driver offers

Fluent Meshing's volume fills, mapped to what the FoamWin build ships (measured on the Flanged pipe
demo, 2026-11-07; the numbers are in ADR-0032):

==============  =================================  ===========================================
mesher id       utilities                          cells it makes
==============  =================================  ===========================================
``cfmesh``      ``cartesianMesh``                  hex-dominant: a Cartesian core, trimmed polyhedra
                                                   at the wall
``cfmesh_tet``  ``tetMesh``                        tetrahedra
``cfmesh_poly`` ``pMesh``                          polyhedra
``polyhex``     ``cartesianMesh`` → ``polyDualMesh``  poly-hexcore: the dual of a Cartesian mesh is
                                                   hexahedral in the core and polyhedral where the
                                                   octree transitions and at the wall
==============  =================================  ===========================================

## Why it reuses the snappy snapshot

cfMesh needs exactly what snappy needs from the tree: one surface per boundary tag (so the patch
names are the user's tag names), the per-surface target sizes, and the wall layer counts. The
snapshot builder (`stokes.mesh.snapshot.build_cfmesh_snapshot`) builds the snappy record and joins
its per-tag STLs into **one multi-solid STL**, because cfMesh reads a single `surfaceFile` and names
a patch after each `solid`.

## Two things measured, not assumed

* **cfMesh writes every patch as `type empty`.** Measured: the boundary file of an untouched
  `cartesianMesh` run on the pipe listed `inlet`, `outlet` and `walls` all as `empty`, and
  `checkMesh` then failed the 1-D/2-D test. `renameBoundary.newPatchNames` sets each patch's type
  from its tag kind, which is why the dictionary always carries that block.
* **Layers before the dual, not after.** `generateBoundaryLayers` run on a dual mesh left 6,909
  unused points (checkMesh: 2 failed checks); `cartesianMesh` growing the layers and
  `polyDualMesh` converting the layered mesh passed every check (max non-orthogonality 27.8°).

## The polyhedral type flattens its symmetry planes

**Measured on the mixing elbow (2026-11-08):** `pMesh` left 49 points of the symmetry plane up to
3.3 mm off it (5 mm cells) along the edge where a pipe wall meets the plane, though the surface it
was given holds the plane exactly, and k-omega SST diverged from those cells. cfMesh's own
`improveSymmetryPlanes` moves the plane's points back onto one plane, after which the same SST case
converged (residuals 1.6e-5). It acts only on patches typed `symmetryPlane`, and OpenFOAM 14's
`symmetryPlane` refuses a plane that is flat to 1e-4 rather than 1e-15 ("Symmetry plane ... is not
planar"), so the patch is meshed as `symmetryPlane`, flattened, and set back to `symmetry` with
`foamDictionary` before `checkMesh`. Only a symmetry surface that is itself planar is treated so.
The tetrahedral and hex-dominant types are not: the same utility inverted cells on both (3 on the
elbow's tet mesh).

## The tetrahedral and hex-dominant types snap theirs, as far as the cells allow

**Measured on the mixing elbow (2026-11-09):** the app's own realizable k-epsilon case on the tet
mesh died at iteration 113 with a negative temperature, a runaway that starts in cells beside the
bent plane (with plain schemes it is NaN by iteration 68), and the polyhedral mesh, whose plane is
flat, converges. A full snap of the tet plane's points inverts a cell, so the agent's `flatten`
action (`stokes_agent.flatten`) moves each point by as much of its move as the cells around it
allow: 76 to 78 points off, all but 3 or 4 moved fully, worst remaining offset 0.27 to 0.58 mm
(5 to 12 % of a cell), every cell still valid. The same case on the flattened mesh runs its 500
iterations. It runs after the fill and before `checkMesh`, never fails the job, and the mesh
service reports whatever is still bent (`stokes.mesh.flatness`).

## Purity

Like every driver this runs nothing and touches no disk: a snapshot in, case files and steps out.
"""

from __future__ import annotations

import dataclasses
import math
from typing import Any

from stokes.compile.foam import Dict, Entry, Quoted, Raw, Tuple_, Word, render_file
from stokes.compile.parallel import checked_cores
from stokes.mesh.controls import (
    ALIGNED_FILE,
    STOPS,
    TOOL,
    finish_steps,
    number_text,
    surface_steps,
    turned_here,
)
from stokes.mesh.drivers.refine_entries import (
    CFMESH_NUDGE,
    cfmesh_bodies,
    cfmesh_near,
    cfmesh_objects,
    cfmesh_slabs,
)
from stokes.mesh.edge_sizes import SIZES_FILE
from stokes.mesh.errors import MeshInvalid
from stokes.mesh.turned import turned
from stokes.mesh.two_d import FRONT_AND_BACK

#: Bumped when any emitted text changes; it enters the mesh basis.
DRIVER_VERSION = "cfmesh/4"

#: The types whose planar symmetry patches are flattened after the fill (see the module docstring).
FLATTENS: frozenset[str] = frozenset({"cfmesh_poly"})

#: The types whose planar symmetry patches are SNAPPED onto their plane after the fill, by the
#: agent's `flatten` action (`stokes_agent.flatten`): `improveSymmetryPlanes` inverts cells here.
SNAPS: frozenset[str] = frozenset({"cfmesh", "cfmesh_tet"})
SNAP_STEP = "flattenSymmetry"

#: The step that flattens, and the stem of the steps that set each plane back to `symmetry`.
FLATTEN_STEP = "improveSymmetryPlanes"
RESTORE_STEP = "symmetryType"

#: The boundary file `foamDictionary` edits, and the one value it may set.
BOUNDARY_FILE = "constant/polyMesh/boundary"
SYMMETRY = "symmetry"

#: The one surface cfMesh reads: the per-tag STLs joined, a `solid` per tag.
GEOMETRY_FOLDER = "constant/geometry"
SURFACE_FILE = f"{GEOMETRY_FOLDER}/domain.stl"
#: The same surface with its sharp edges marked (`surfaceFeatureEdges`, ADR-0070).
MARKED_FILE = "constant/geometry/domain.fms"
#: The outline of a swept body, which `cartesian2DMesh` meshes (ADR-0070).
RIBBON_FILE = "constant/geometry/ribbon.stl"
#: The same with its corners marked: the 2D mesher cuts off any that lies inside one boundary.
MARKED_RIBBON_FILE = "constant/geometry/ribbon.fms"
#: The solid the wrapping step gives the openings it covered.
COVER = "cover"

#: Mesher id -> the utilities that build the volume, in order.
VOLUME_STEPS: dict[str, tuple[str, ...]] = {
    "cfmesh": ("cartesianMesh",),
    "cfmesh_tet": ("tetMesh",),
    "cfmesh_poly": ("pMesh",),
    "polyhex": ("cartesianMesh", "polyDualMesh"),
    "swept": ("cartesian2DMesh",),
    "structured": (),  # the tool makes it by itself (`_structured`)
}

#: The meshers this driver serves.
MESHERS: tuple[str, ...] = tuple(VOLUME_STEPS)

#: The `polyDualMesh` feature angle floor, in degrees. **The dual keeps an edge whose faces meet
#: sharper than this**, and too small an angle splits nearly every curved-wall cell into several
#: (the faceted CAD reads as features). 70 is what the measured run used; a user's sharper
#: `feature_angle` is honoured above it.
DUAL_MIN_FEATURE_ANGLE = 70.0

#: The floor when the walls carry layers. **Measured 2026-11-20** on a pipe tee and a four-branch
#: manifold, 3 layers, the same layered `cartesianMesh` (checkMesh clean) given to `polyDualMesh`:
#: at 70 degrees the dual kept the ~90 degree concave rim where the branch meets the main pipe as a
#: feature, folded the layer cells there and left 7 and 8 negative-volume cells (5 failed checks,
#: max non-orthogonality 169 and 142 degrees); at 30 it was worse (19 and 39). At 120 and at 179
#: both passed every check (max non-orthogonality 41 and 40 degrees). `-concaveMultiCells` and
#: `-splitAllFaces` removed the negative cells but still failed 1 to 3 checks. Edges BETWEEN
#: patches (an inlet's rim) stay features at any angle; a sharp edge within one wall patch is
#: what this gives up, rounded by at most half a cell. The unlayered dual keeps 70: the same two
#: geometries pass there.
DUAL_LAYERED_MIN_FEATURE_ANGLE = 120.0

#: Seconds per volume step. cfMesh meshes the demo in 8 to 43 s; an hour leaves room for real
#: parts without letting a wedged process hold the job for ever.
VOLUME_TIMEOUT_S = 3600
#: Seconds for the flatten action: reading a mesh in Python is the cost (3 s for 566,000 faces).
SNAP_TIMEOUT_S = 1800


def write(snap: Any) -> dict[str, str]:
    """`system/meshDict`, `system/controlDict` and the joined surface."""
    if snap.shared_faces:
        return _write_shared(snap)
    if snap.apart:
        return _write_bodies(snap)
    _validate(snap)
    if turned_here(snap):
        snap = turned(snap, SURFACE_FILE, GEOMETRY_FOLDER)
    from stokes.mesh.drivers.blockmesh import _control_dict

    files = {"system/controlDict": _control_dict()}
    if snap.mesher != "structured":
        files["system/meshDict"] = _mesh_dict(snap)
    files.update(snap.stl_files)
    if getattr(snap, "placed", ()):
        files.update(_write_placed(snap, files))
    return files


def _write_placed(snap: Any, files: dict[str, str]) -> dict[str, str]:
    """The dictionary and surface of each body that is placed, and the main mesh's own under a name:
    they are meshed one after the other in the same place."""
    from stokes.mesh.apart import surface_file
    from stokes.mesh.placed import MAIN

    out: dict[str, str] = {}
    for name, own in [(b.name, write(b.snap)) for b in snap.placed] + [(MAIN, files)]:
        out[f"system/{name}/meshDict"] = own["system/meshDict"]
        out[surface_file(name)] = own[SURFACE_FILE]
        kept = ("system/controlDict", "system/meshDict", SURFACE_FILE)
        out.update({k: v for k, v in own.items() if k not in kept})
    return out


def _placed_first(snap: Any) -> list[dict[str, Any]]:
    """The mesh of each body that is placed, made or taken from a finished job, then the main
    mesh's files put back. Not for a preview, which shows the main mesh alone."""
    from stokes.mesh.placed import MAIN

    if not getattr(snap, "placed", ()) or "stop_after" in snap.controls:
        return []
    run: list[dict[str, Any]] = []
    for number, body in enumerate(snap.placed, start=2):
        name = body.name
        if job := snap.reuse.get(name):
            action = {"op": "reuse_mesh", "job": job, "region": name}
            made = [{"name": "reuse", "argv": [], "timeout_s": 900, "action": action}]
        else:
            start = [TOOL, "region-start", ".", "--name", name]
            store = [TOOL, "region-store", ".", "--name", name]
            made = [
                {"name": "start", "argv": start, "timeout_s": 300},
                *body_steps(body.snap),
                {"name": "store", "argv": store, "timeout_s": 300},
            ]
        run += [{**step, "name": f"{step['name']}{number}"} for step in made]
    back = [TOOL, "region-start", ".", "--name", MAIN]
    return [*run, {"name": "start", "argv": back, "timeout_s": 300}]


def steps(snap: Any) -> list[dict[str, Any]]:
    """The volume utilities for the chosen type, then `checkMesh`.

    **`threads`, not `ranks`.** cfMesh parallelises with OpenMP inside one process, so the
    settings' `cores` becomes the step's thread count (the agent sets `OMP_NUM_THREADS`); MPI
    cfMesh needs a decomposed surface and is left for later (ADR-0032).
    """
    if snap.shared_faces:
        return _steps_of_shared(snap)
    if snap.apart:
        return _steps_of_bodies(snap)
    cores = checked_cores(snap.cores)
    run: list[dict[str, Any]] = _placed_first(snap)
    if snap.mesher != "swept":  # whose outline is marked instead
        run += surface_steps(snap.controls, snap, SURFACE_FILE, MARKED_FILE)
    for utility in VOLUME_STEPS[str(snap.mesher)]:
        if utility == "polyDualMesh":
            run.append(
                {
                    "name": "polyDualMesh",
                    "argv": ["polyDualMesh", _angle(dual_feature_angle(snap))],
                    "timeout_s": VOLUME_TIMEOUT_S,
                }
            )
            continue
        step: dict[str, Any] = {
            "name": utility,
            "argv": [utility],
            "timeout_s": VOLUME_TIMEOUT_S,
        }
        if cores > 1:
            step["threads"] = cores
        if (snap.controls.get("layer_smoothing") or {}).get("way") == "limits":
            step["parse"] = "cfMesh"
        run.append(step)
    if snap.mesher == "swept":
        run = _swept(snap, run)
    if snap.mesher == "structured":
        run = [_structured(snap)]
    if "align_with" in snap.controls:
        argv = [TOOL, "align-back", ".", "--surface", ALIGNED_FILE]
        run.append({"name": "alignBack", "argv": argv, "timeout_s": 900})
    planes = flattened_planes(snap)
    if planes:
        run.append({"name": FLATTEN_STEP, "argv": [FLATTEN_STEP], "timeout_s": VOLUME_TIMEOUT_S})
        for position, patch in enumerate(planes):
            run.append(
                {
                    "name": RESTORE_STEP if position == 0 else f"{RESTORE_STEP}{position + 1}",
                    "argv": [
                        "foamDictionary",
                        BOUNDARY_FILE,
                        "-entry",
                        f"entry0/{patch}/type",
                        "-set",
                        SYMMETRY,
                    ],
                    "timeout_s": 120,
                }
            )
    for position, patch in enumerate(snapped_planes(snap)):
        run.append(
            {
                "name": SNAP_STEP if position == 0 else f"{SNAP_STEP}{position + 1}",
                "argv": [],
                "timeout_s": SNAP_TIMEOUT_S,
                "action": {"op": "flatten", "patch": patch},
            }
        )
    run.append({"name": "checkMesh", "argv": ["checkMesh"], "timeout_s": 600, "parse": "checkMesh"})
    return run


#: The program that grows layers in a finished mesh.
LAYERS = "generateBoundaryLayers"
#: Every wall the bodies share, as one surface: the mesh is made finer round it.
SHARED_WALLS = f"{GEOMETRY_FOLDER}/shared_walls.stl"


def _as_one_body(snap: Any) -> Any:
    """The record of the one mesh all the bodies are cut from: their outer surfaces together."""
    solids = _solids(snap)
    outer = "".join(text for name, text in solids if "_to_" not in name)
    return dataclasses.replace(
        snap,
        shared_faces=False,
        apart=(),
        zones=(),
        layer_counts={},  # grown in each flow by itself, once its walls are there
        stl_files={SURFACE_FILE: outer},
    )


def _solids(snap: Any) -> list[tuple[str, str]]:
    """Every solid of every body's surface: its name and its text, shared walls among them."""
    out = []
    for body in snap.apart:
        for text in str(body.stl_files[SURFACE_FILE]).split("endsolid"):
            at = text.find("solid ")
            if at >= 0:
                name = text[at:].split(None, 2)[1]
                out.append((name, f"{text[at:]}endsolid {name}\n"))
    return out


def _write_shared(snap: Any) -> dict[str, str]:
    """One dictionary for all the bodies, and each body's own closed surface to cut along."""
    from stokes.mesh.apart import surface_file

    shared = {str(s.name) for body in snap.apart for s in body.surfaces if "_to_" in str(s.name)}
    size = min(float(s.requested) for b in snap.apart for s in b.surfaces if s.name in shared)
    one = _as_one_body(snap)
    one = dataclasses.replace(one, controls={**one.controls, "shared_walls": size})
    files = write(one)
    walls = [text for name, text in _solids(snap) if name in shared]
    files[SHARED_WALLS] = "".join(walls)
    for zone, body in zip(snap.zones, snap.apart, strict=True):
        files[surface_file(zone.name)] = body.stl_files[SURFACE_FILE]
    for name, body in _layered(snap):
        files[f"system/{name}/meshDict"] = write(body)["system/meshDict"]
    return files


def _layered(snap: Any) -> list[tuple[str, Any]]:
    """The regions that get layers, each with its own record.

    Only the shared walls get them: layers on a wall beside one would split its faces, and the body
    on its other side has those faces too."""
    held = []
    for zone, body in zip(snap.zones, snap.apart, strict=True):
        counts = {k: n for k, n in body.layer_counts.items() if k.startswith(f"{zone.name}_to_")}
        if any(int(n) > 0 for n in counts.values()):
            held.append((zone.name, dataclasses.replace(body, layer_counts=counts)))
    return held


def _layer_steps(snap: Any) -> list[dict[str, Any]]:
    """Layers inside each flow that asks for them, then the walls coupled again."""
    run: list[dict[str, Any]] = []
    cores = checked_cores(snap.cores)
    for number, (name, _body) in enumerate(_layered(snap), start=1):
        tail = "" if number == 1 else str(number)
        start = [TOOL, "layers-start", ".", "--name", name]
        finish = [TOOL, "layers-finish", ".", "--name", name]
        grow: dict[str, Any] = {
            "name": f"{LAYERS}{tail}",
            "argv": [LAYERS],
            "timeout_s": VOLUME_TIMEOUT_S,
        }
        if cores > 1:
            grow["threads"] = cores
        run += [
            {"name": f"layersStart{tail}", "argv": start, "timeout_s": 600},
            grow,
            {"name": f"layersFinish{tail}", "argv": finish, "timeout_s": 600},
        ]
    if run:
        regions = ",".join(zone.name for zone in snap.zones)
        argv = [TOOL, "couple", ".", "--regions", regions]
        run.append({"name": "couple", "argv": argv, "timeout_s": 1800})
    return run


def _steps_of_shared(snap: Any) -> list[dict[str, Any]]:
    """All the bodies meshed as one, then cut apart. The tool improves each region by itself and
    holds its boundary, so the shared faces stay the same on both sides."""
    one = _as_one_body(snap)
    made = [step for step in steps(one) if step["name"] != "checkMesh"]
    argv = [TOOL, "share", ".", "--regions", ",".join(z.name for z in snap.zones)]
    argv += ["--angle", number_text(float(snap.feature_angle or 30.0))]
    argv += ["--non-orthogonality", number_text(0.95 * float(snap.max_non_ortho))]
    argv += ["--skewness", number_text(0.9 * float(snap.max_skewness))]
    return [
        {"name": "checkTools", "argv": [TOOL, "--version"], "timeout_s": 60},
        *made,
        {
            "name": "splitMeshRegions",  # the name the regions' order is read under
            "argv": argv,
            "timeout_s": 3600,
            "parse": "splitMeshRegions",
        },
        *_layer_steps(snap),
        {"name": "checkMesh", "argv": ["checkMesh"], "timeout_s": 600, "parse": "checkMesh"},
    ]


def _write_bodies(snap: Any) -> dict[str, str]:
    """Each body's own dictionary and surface (`stokes.mesh.apart`): `stokesmesh region-start`
    puts one body's in the place the meshers read before it is meshed."""
    from stokes.mesh.apart import surface_file

    files: dict[str, str] = {}
    for zone, body in zip(snap.zones, snap.apart, strict=True):
        own = write(body)
        files[f"system/{zone.name}/meshDict"] = own.pop("system/meshDict")
        files[surface_file(zone.name)] = own.pop(SURFACE_FILE)
        files.update(own)
    files.update({k: v for k, v in snap.stl_files.items() if k not in files})
    return files


#: The meshers `stokesmesh bodies` runs by itself.
TOGETHER = frozenset({"cartesianMesh", "tetMesh", "pMesh"})


def body_steps(body: Any) -> list[dict[str, Any]]:
    """What makes one body's mesh, from its surface to its last improvement."""
    made = [step for step in steps(body) if step["name"] != "checkMesh"]
    return [*made, *finish_steps(body.controls, body)]


def _side_by_side(snap: Any) -> dict[str, Any] | None:
    """The one step that meshes the bodies at the same time, or None to take them in turn.

    cfMesh gains little from more threads, and bodies have nothing to do with each other until
    their walls are coupled. `stokesmesh bodies` marks edges, meshes and improves; a body that
    needs any other step, or steps unlike another's, is meshed in turn with the rest."""
    cores = checked_cores(snap.cores)
    fresh = [
        (zone.name, body_steps(body))
        for zone, body in zip(snap.zones, snap.apart, strict=True)
        if not snap.reuse.get(zone.name)
    ]
    if cores < 2 or len(fresh) < 2:
        return None
    argv = [TOOL, "bodies", "."]
    extra: set[tuple[str, ...]] = set()
    for name, made in fresh:
        mesher = [step for step in made if step["name"] in TOGETHER and "parse" not in step]
        others = [step["argv"] for step in made if step not in mesher]
        if len(mesher) != 1:
            return None
        words: list[str] = []
        for other in others:
            if other[:3] == ["surfaceFeatureEdges", SURFACE_FILE, MARKED_FILE] and len(other) == 5:
                words += ["--mark", other[4]]
            elif other[:3] == [TOOL, "improve", "."]:
                words += ["--improve", other[4], other[6]]
            else:
                return None
        extra.add(tuple(words))
        argv += ["--body", name, str(mesher[0]["name"])]
    if len(extra) != 1:
        return None
    argv += ["--cores", str(cores), *extra.pop()]
    return {"name": "meshBodies", "argv": argv, "timeout_s": VOLUME_TIMEOUT_S * len(fresh)}


def _steps_of_bodies(snap: Any) -> list[dict[str, Any]]:
    """Every body's mesh, at the same time where `_side_by_side` can, then their walls coupled and
    the whole mesh checked."""
    run: list[dict[str, Any]] = [
        {"name": "checkTools", "argv": [TOOL, "--version"], "timeout_s": 60}
    ]
    together = _side_by_side(snap)
    for zone, body in zip(snap.zones, snap.apart, strict=True):
        name = zone.name
        if job := snap.reuse.get(name):
            action = {"op": "reuse_mesh", "job": job, "region": name}
            run.append({"name": "reuse", "argv": [], "timeout_s": 900, "action": action})
            continue
        if together is not None:
            continue
        start = [TOOL, "region-start", ".", "--name", name]
        store = [TOOL, "region-store", ".", "--name", name]
        run += [
            {"name": "start", "argv": start, "timeout_s": 300},
            *body_steps(body),
            {"name": "store", "argv": store, "timeout_s": 300},
        ]
    if together is not None:
        run.append(together)
    regions = ",".join(zone.name for zone in snap.zones)
    run.append(
        {
            "name": "splitMeshRegions",  # the name the regions' order is read under
            "argv": [TOOL, "couple", ".", "--regions", regions],
            "timeout_s": 1800,
            "parse": "splitMeshRegions",
        }
    )
    run.append({"name": "checkMesh", "argv": ["checkMesh"], "timeout_s": 600, "parse": "checkMesh"})
    taken: dict[str, int] = {}
    for step in run:
        name = str(step["name"])
        taken[name] = taken.get(name, 0) + 1
        if taken[name] > 1:
            step["name"] = f"{name}{taken[name]}"
    return run


def _swept(snap: Any, run: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The 2D mesher's steps with the outline drawn before and carried through after (ADR-0070)."""
    sweep = snap.controls.get("sweep") or {"layers": 0, "ratio": 1.0, "thin": False}
    prepare = [TOOL, "sweep-prepare", SURFACE_FILE, "-o", RIBBON_FILE]
    prepare += ["--size", number_text(float(snap.base_size))]
    if sweep["thin"]:
        prepare.append("--thin")
    if flat := sweep.get("flat"):
        prepare += ["--direction", ",".join("1" if axis == flat else "0" for axis in "xyz")]
    finish = [TOOL, "sweep-finish", ".", "--surface", SURFACE_FILE]
    if sweep["layers"] > 0:
        finish += ["--layers", str(sweep["layers"])]
    else:
        finish += ["--size", number_text(float(snap.base_size))]
    finish += ["--ratio", number_text(sweep["ratio"]), "--both-ends"]
    walls = [str(s.region or s.name) for s in snap.surfaces if str(s.patch_type) == "wall"]
    if walls:
        finish += ["--walls", ",".join(walls)]
    if flat:
        finish += ["--flat", FRONT_AND_BACK]
    marking = {**snap.controls, "mark_edges": True}
    return [
        {"name": "sweepPrepare", "argv": prepare, "timeout_s": 900},
        *surface_steps(marking, snap, RIBBON_FILE, MARKED_RIBBON_FILE),
        *run,
        {"name": "sweepFinish", "argv": finish, "timeout_s": 3600},
    ]


def _structured(snap: Any) -> dict[str, Any]:
    """The one step of a structured mesh: its cells straight from the surface (ADR-0070)."""
    argv = [TOOL, "blocks", ".", "--surface", SURFACE_FILE]
    argv += ["--size", number_text(float(snap.base_size))]
    ratio = float((snap.layer_settings or {}).get("expansion_ratio", 1.2))
    if (first := _first_cell(snap, ratio)) > 0.0:
        argv += ["--first", number_text(first), "--ratio", number_text(ratio)]
    if along := float((snap.controls.get("structured") or {}).get("along", 0.0)):
        argv += ["--along", number_text(along)]
    for option, kind in (("--walls", "wall"), ("--symmetry", SYMMETRY)):
        named = [str(s.region or s.name) for s in snap.surfaces if str(s.patch_type) == kind]
        if named:
            argv += [option, ",".join(named)]
    if zones := snap.inner_zones:
        argv += ["--zones", ",".join(f"{z.name}={GEOMETRY_FOLDER}/{z.file}" for z in zones)]
    argv += ["--most", str(int(snap.max_cells))]
    return {"name": "structuredMesh", "argv": argv, "timeout_s": VOLUME_TIMEOUT_S}


def _first_cell(snap: Any, ratio: float) -> float:
    """The first cell's height at the walls; 0 when none has layers. One grid runs through the whole
    body, so every wall gets the same, and it goes on growing until it has the base size."""
    count = max((int(n) for n in snap.layer_counts.values()), default=0)
    if count <= 0:
        return 0.0
    settings, base = dict(snap.layer_settings or {}), float(snap.base_size)
    mode = str(snap.controls.get("layer_mode") or settings.get("mode") or "final_ratio")
    first = float(settings.get("first_layer_height", 0.0) or 0.0)
    total = float(snap.controls.get("total_layer_thickness", 0.0) or 0.0)
    if mode in ("first_height", "first_and_total") and first > 0.0:
        return first
    if mode == "total" and total > 0.0:
        return total / sum(ratio**k for k in range(count))
    if mode == "aspect_ratio" and (aspect := snap.controls.get("layer_aspect_ratio")):
        return base / float(aspect)
    return base / ratio**count


def _surface_file(snap: Any) -> str:
    """The surface the mesher reads: as staged, with its edges marked, or a swept body's outline."""
    if snap.mesher == "swept":
        return MARKED_RIBBON_FILE
    if snap.controls.get("mark_edges"):
        return MARKED_FILE
    return ALIGNED_FILE if "align_with" in snap.controls else SURFACE_FILE


def flattened_planes(snap: Any) -> tuple[str, ...]:
    """The planar `symmetry` patches of a type in `FLATTENS`, for `improveSymmetryPlanes`."""
    return _planar_symmetry(snap) if str(snap.mesher) in FLATTENS else ()


def snapped_planes(snap: Any) -> tuple[str, ...]:
    """The planar `symmetry` patches of a type in `SNAPS`, for the agent to snap."""
    return _planar_symmetry(snap) if str(snap.mesher) in SNAPS else ()


def _planar_symmetry(snap: Any) -> tuple[str, ...]:
    """The planar `symmetry` surfaces of the snapshot, by patch name.

    **Planar is judged on the surface the mesher is given**, not assumed from the boundary kind: a
    curved symmetry surface is legal (`symmetry`, not `symmetryPlane`), and flattening one would
    move its points onto a plane that is not there.
    """
    solids = _solid_points(str(snap.stl_files.get(SURFACE_FILE, "")))
    planes: list[str] = []
    for surface in snap.surfaces:
        if str(surface.patch_type) != SYMMETRY:
            continue
        points = solids.get(str(surface.name))
        if points and _planar(points):
            planes.append(str(surface.region or surface.name))
    return tuple(planes)


def _solid_points(text: str) -> dict[str, list[tuple[float, float, float]]]:
    """Each `solid`'s vertices in an ASCII multi-solid STL (the joined surface)."""
    solids: dict[str, list[tuple[float, float, float]]] = {}
    current: list[tuple[float, float, float]] | None = None
    for line in text.splitlines():
        words = line.split()
        if not words:
            continue
        if words[0] == "solid":
            current = solids.setdefault(words[1] if len(words) > 1 else "", [])
        elif words[0] == "endsolid":
            current = None
        elif words[0] == "vertex" and current is not None and len(words) == 4:
            try:
                current.append((float(words[1]), float(words[2]), float(words[3])))
            except ValueError:
                continue
    return solids


def _planar(points: list[tuple[float, float, float]]) -> bool:
    """Every vertex of the surface on one plane, to the flatness module's tolerance."""
    import numpy as np

    from stokes.mesh.flatness import PLANAR_TOLERANCE, offsets

    array = np.unique(np.asarray(points, dtype=np.float64), axis=0)
    if len(array) == 3:
        return True  # three points always lie on a plane; one triangle is a planar face
    distance = offsets(array)
    if distance is None:
        return False
    extent = float(np.linalg.norm(array.max(axis=0) - array.min(axis=0)))
    return float(distance.max()) <= PLANAR_TOLERANCE * extent


def dual_feature_angle(snap: Any) -> float:
    """The angle `polyDualMesh` is given: the settings' feature angle, never below the floor.

    The floor is higher when any wall carries layers (`DUAL_LAYERED_MIN_FEATURE_ANGLE`).
    """
    counts = getattr(snap, "layer_counts", None) or {}
    layered = any(int(n) > 0 for n in counts.values())
    floor = DUAL_LAYERED_MIN_FEATURE_ANGLE if layered else DUAL_MIN_FEATURE_ANGLE
    return max(float(getattr(snap, "feature_angle", 0.0) or 0.0), floor)


def cell_count(snap: Any) -> int:
    """The cells a uniform fill of the domain's box at the base size would hold.

    **An order of magnitude before the job, as snappy's background count is**: cfMesh refines at
    the surfaces and keeps only the inside, so the real count comes from `checkMesh` afterwards.
    """
    box = getattr(snap, "domain_bbox", None) or snap.bbox
    size = float(snap.base_size)
    if size <= 0:
        return 0
    return int(math.prod(max(1, math.ceil((box[i + 3] - box[i]) / size)) for i in range(3)))


def patch_types(snap: Any) -> dict[str, str]:
    """Patch name -> boundary type: the tag names, as `renameBoundary` writes them."""
    types = {str(s.region or s.name): str(s.patch_type) for s in snap.surfaces}
    for body in getattr(snap, "placed", ()):
        own = patch_types(body.snap)
        types = {name: kind for name, kind in own.items() if name != body.outer} | types
    return types


# ---------------------------------------------------------------------------------- the dictionary


def _mesh_dict(snap: Any) -> str:
    """`system/meshDict`: the surface, the sizes, the patch names and types, and the layers."""
    base = float(snap.base_size)
    entries: list[Entry] = []
    flow = [Entry("restartFromLatestStep", Word("yes"))] if getattr(snap, "go_on", False) else []
    if stop := snap.controls.get("stop_after"):
        flow.append(Entry("stopAfter", Word(STOPS[stop])))
    if flow:
        entries.append(Entry("workflowControls", Dict(tuple(flow))))
    entries += [
        Entry(
            "surfaceFile",
            Quoted(_surface_file(snap)),
        ),
        Entry("maxCellSize", Raw(_num(base))),
    ]
    near = cfmesh_near(snap)
    refined = []
    for s in snap.surfaces:
        region = near.get(str(s.name))
        size = float(s.requested) if region is None else float(region["size"])
        if not 0.0 < size < base:
            continue
        body = [Entry("cellSize", Raw(_num(size)))]
        if region is not None:
            # The size holds to this distance from the faces, not only on them.
            body.append(Entry("refinementThickness", Raw(_num(float(region["distance"])))))
        refined.append(Entry(str(s.name), Dict(tuple(body))))
    if refined:
        # **Per patch, from the same precedence snappy's levels come from** (boundary size >
        # body size > surface size > the wall rule), so switching mesher keeps the sizes asked
        # for. cfMesh takes a length directly; no level arithmetic is involved.
        entries.append(Entry("localRefinement", Dict(tuple(refined))))
    if fitting := snap.controls.get("fitting"):
        rows = tuple(Entry(name, Raw(_num(float(value)))) for name, value in fitting.items())
        entries.append(Entry("surfaceFitting", Dict(rows)))
    sizing = _automatic_sizing(snap.controls)
    if sizing is not None:
        entries.append(Entry("automaticSizing", sizing))
    entries.extend(_thin_places(snap.controls))
    objects = cfmesh_objects(snap.refinement_regions, base)
    if objects is not None:
        entries.append(Entry("objectRefinements", objects))
    bodies = cfmesh_bodies(snap.refinement_regions, base, GEOMETRY_FOLDER)
    if (size := float(snap.controls.get("shared_walls", base))) < base:
        walls = Entry(
            "sharedWalls",
            Dict(
                (
                    Entry("surfaceFile", Quoted(SHARED_WALLS)),
                    Entry("cellSize", Raw(_num(size * CFMESH_NUDGE))),
                    Entry("refinementThickness", Raw(_num(2.0 * size))),
                )
            ),
        )
        bodies = Dict((walls, *(bodies.items if bodies is not None else ())))
    if bodies is not None:
        entries.append(Entry("surfaceMeshRefinement", bodies))
    slabs = cfmesh_slabs(snap.refinement_regions, base)
    if slabs is not None:
        entries.append(Entry("anisotropicSources", slabs))
    # **A plane to be flattened is meshed as `symmetryPlane`**: `improveSymmetryPlanes` acts on no
    # other type, and a later step sets it back to `symmetry` (the module docstring).
    flatten = set(flattened_planes(snap))

    def meshed_type(surface: Any) -> str:
        name = str(surface.region or surface.name)
        return "symmetryPlane" if name in flatten else str(surface.patch_type)

    entries.append(
        Entry(
            "renameBoundary",
            Dict(
                (
                    Entry(
                        "newPatchNames",
                        Dict(
                            tuple(
                                Entry(
                                    str(s.name),
                                    Dict(
                                        (
                                            Entry("newName", Word(str(s.region or s.name))),
                                            Entry("type", Word(meshed_type(s))),
                                        )
                                    ),
                                )
                                for s in snap.surfaces
                            )
                            + _cover(snap)
                        ),
                    ),
                )
            ),
        )
    )
    layers = _layers(snap)
    if layers is not None:
        entries.append(Entry("boundaryLayers", layers))
    return render_file("meshDict", Dict(tuple(entries)), location="system")


def _thin_places(controls: dict[str, Any]) -> list[Entry]:
    """Whether places narrower than a cell get cells, for the whole part and wall by wall.

    cfMesh leaves them out of its own accord. A wall's `keep` is for that case; its `remove` for a
    part whose thin places are kept, which opening the touching places also needs.
    """
    walls = controls.get("thin_walls") or {}

    def names(wish: str) -> Tuple_:
        return Tuple_(tuple(Word(name) for name in walls[wish]))

    if not controls.get("keep_thin_passages") and not controls.get("open_touching"):
        return [Entry("keepCellsIntersectingPatches", names("keep"))] if "keep" in walls else []
    out = [Entry("keepCellsIntersectingBoundary", 1)]
    if controls.get("open_touching"):
        out.append(Entry("checkForGluedMesh", 1))
    if "remove" in walls:
        out.append(Entry("removeCellsIntersectingPatches", names("remove")))
    return out


def _cover(snap: Any) -> tuple[Entry, ...]:
    """The openings a wrap covered become `unassigned` walls, as faces in no boundary do."""
    if snap.controls.get("surface_step") != "wrap":
        return ()
    if any(str(s.region or s.name) == "unassigned" for s in snap.surfaces):
        return ()
    body = Dict((Entry("newName", Word("unassigned")), Entry("type", Word("wall"))))
    return (Entry(COVER, body),)


def _automatic_sizing(controls: dict[str, Any]) -> Dict | None:
    """`automaticSizing`, StokesMesh's cell sizes from the shape, or None when no rule is on."""
    if "smallest_size" not in controls and "sizes_from" not in controls:
        return None
    # The sizes in the file are the user's own, so no rule's limit stands above them
    smallest = [controls[k] for k in ("smallest_size", "smallest_from") if k in controls]
    entries = [Entry("minCellSize", Raw(_num(float(min(smallest)))))]
    if "sizes_from" in controls:
        entries.append(Entry("sizesFrom", Quoted(SIZES_FILE)))
    words = {
        "curvature_angle": "curvatureAngle",
        "gap_cells": "cellsAcrossGaps",
        "part_gap_cells": "cellsBetweenParts",
        "triangle_cells": "cellsPerTriangleEdge",
        "largest_gap": "largestGap",
        "sticky_gap": "stickyDistance",
        "size_rows": "cellsBetweenLevels",
    }
    entries += [
        Entry(word, Raw(_num(float(controls[name]))))
        for name, word in words.items()
        if name in controls
        # From the exact shape the sizes are in the file, worked out already
        and not (name == "curvature_angle" and "curvature_source" in controls)
    ]
    if fixed := controls.get("fixed_sizes"):
        kept = Dict((Entry("fixedSize", Word("yes")),))
        entries.append(Entry("patches", Dict(tuple(Entry(str(name), kept) for name in fixed))))
    return Dict(tuple(entries))


def _layers(snap: Any) -> Dict | None:
    """`boundaryLayers`, walls only, or None when no wall asked for a layer.

    **Per patch with no global count**: a global `nLayers` would grow layers on the inlet and
    outlet too, and Stokes's layer rule is walls only. `thicknessRatio` is the expansion ratio;
    in first-height mode the first layer's height caps `maxFirstLayerThickness`. cfMesh has no
    final-ratio control - it sizes the layers from the local cell - so that mode writes the count
    and the ratio only (ADR-0032 records the gap).
    """
    counts = {name: int(n) for name, n in snap.layer_counts.items() if int(n) > 0}
    if not counts:
        return None
    settings = dict(snap.layer_settings or {})
    ratio = float(settings.get("expansion_ratio", 1.2))
    first = float(settings.get("first_layer_height", 0.0) or 0.0)
    first_height = settings.get("mode") in ("first_height", "first_and_total") and first > 0.0
    per_patch: list[Entry] = []
    walls = snap.controls.get("wall_layers") or {}
    # Where two walls meet without a corner, cfMesh gives both the larger number of layers unless
    # each is told to keep its own.
    own_counts = int(len(set(counts.values())) > 1)
    for name in sorted(counts):
        own = walls.get(name, {})
        body: list[Entry] = [
            Entry("nLayers", counts[name]),
            Entry("thicknessRatio", Raw(_num(own.get("ratio", ratio)))),
        ]
        finer = _finer_layers(snap.controls, first if first_height else 0.0, own)
        if finer:
            body.extend(finer)
        elif first_height:
            body.append(Entry("maxFirstLayerThickness", Raw(_num(first))))
        body.append(Entry("allowDiscontinuity", own_counts))
        per_patch.append(Entry(name, Dict(tuple(body))))
    return Dict(
        (
            Entry("patchBoundaryLayers", Dict(tuple(per_patch))),
            *_smoothing(snap.controls.get("layer_smoothing") or {}),
        )
    )


def _smoothing(asked: dict[str, Any]) -> tuple[Entry, ...]:
    """Whether the layers' thickness is evened out, and how much that may cost the mesh."""
    if asked.get("way") == "off":
        return (Entry("optimiseLayer", 0),)
    words = {
        "skewness": "allowedSkewness",
        "angle": "allowedNonOrthogonality",
        "evenness": "relThicknessTol",
        "gap_share": "featureSizeFactor",
    }
    limits = tuple(Entry(w, Raw(_num(float(asked[k])))) for k, w in words.items() if k in asked)
    own = (Entry("optimisationParameters", Dict(limits)),) if limits else ()
    return (Entry("optimiseLayer", 1), *own)


def _finer_layers(controls: dict[str, Any], first: float, own: dict[str, float]) -> list[Entry]:
    """The layer settings StokesMesh adds (ADR-0070). Empty when none is on.

    **With them the first height is exact** (`firstLayerThickness`); without them it stays the cap
    cfMesh has (`maxFirstLayerThickness`), so an older mesh is written as it was.
    """
    mode = controls.get("layer_mode")
    names = ("layer_mode", "outer_layers", "layer_fit", "max_layer_step", "layer_exit_angle")
    if not own and not any(name in controls for name in names):
        return []
    out: list[Entry] = []
    if "first" in own or "total" in own:
        # A wall's own heights stand instead of the mesh's: a mixture could contradict itself.
        for key, word in (("first", "firstLayerThickness"), ("total", "totalThickness")):
            if key in own:
                out.append(Entry(word, Raw(_num(own[key]))))
        mode, first = None, 0.0
    if first > 0.0 or mode == "first_and_total":
        out.append(Entry("firstLayerThickness", Raw(_num(first))))
    if mode in ("total", "first_and_total"):
        out.append(Entry("totalThickness", Raw(_num(float(controls["total_layer_thickness"])))))
    if mode == "aspect_ratio":
        out.append(Entry("firstLayerAspectRatio", Raw(_num(float(controls["layer_aspect_ratio"])))))
    if "outer_layers" in controls:
        out.append(Entry("nOuterLayers", int(controls["outer_layers"])))
        ratio = float(controls.get("outer_ratio", 0.0))
        out.append(
            Entry("outerThicknessRatio", Raw(_num(ratio)) if ratio > 0.0 else Word("automatic"))
        )
    if controls.get("layer_fit") == "drop":
        out.append(Entry("keepFirstLayerThickness", Word("yes")))
    if controls.get("layer_fit") == "exact":
        if {e.key for e in out} & {"firstLayerThickness", "firstLayerAspectRatio"}:
            out.append(Entry("exactFirstLayerThickness", Word("yes")))
        elif not own:
            raise MeshInvalid(
                "an exact first layer needs a first height: set the layers by first height, first "
                "height and total, or aspect ratio",
                details={"code": "mesh.invalid", "parameter": "layer_fit"},
            )
    if "max_layer_step" in controls:
        out.append(Entry("maxLayerStep", int(controls["max_layer_step"])))
    if "layer_exit_angle" in controls:
        out.append(Entry("layerExitAngle", Raw(_num(float(controls["layer_exit_angle"])))))
    return out


# ------------------------------------------------------------------------------------- validation


def validate(snap: Any) -> None:
    """The writer's refusals without writing, for the precheck."""
    _validate(snap)


def _validate(snap: Any) -> None:
    """Refuse what cfMesh would mesh wrongly or not at all, naming the reason."""
    if str(snap.mesher) not in VOLUME_STEPS:
        raise MeshInvalid(
            f"the cfMesh driver does not build {snap.mesher!r}",
            details={"code": "mesh.invalid", "mesher": str(snap.mesher)},
        )
    try:
        checked_cores(snap.cores)
    except (TypeError, ValueError) as exc:
        raise MeshInvalid(str(exc), details={"code": "mesh.invalid", "cores": snap.cores}) from exc
    if not snap.surfaces or SURFACE_FILE not in snap.stl_files:
        raise MeshInvalid(
            "no surface to mesh: cfMesh needs the part's closed surface",
            details={"code": "mesh.invalid"},
        )
    base = float(snap.base_size)
    if not math.isfinite(base) or base <= 0.0:
        raise MeshInvalid(
            f"the base size must be a positive length; got {base!r}",
            details={"code": "mesh.invalid"},
        )
    cfmesh_near(snap)  # refuses the near-face regions one patch entry cannot hold
    from stokes.mesh.drivers.snappy import _validate_layers

    # **The same range checks as snappy's layers** (the M-504 review's F2): a loaded project
    # skips the parameter hooks, so the writer re-checks every value it is about to emit.
    _validate_layers(snap)


def _num(value: float) -> str:
    """A length as a dictionary number: 12 significant digits, no binary noise."""
    return f"{value:.12g}"


def _angle(value: float) -> str:
    """The dual's feature angle as the agent's positional pattern accepts it (0-180, 3 decimals)."""
    clamped = min(max(value, 0.0), 180.0)
    text = f"{clamped:.3f}".rstrip("0").rstrip(".")
    return text or "0"
