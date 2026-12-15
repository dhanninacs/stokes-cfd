"""The refinement regions as snappyHexMesh and cfMesh dictionary entries.

Keywords read in the installed FoamWin 14, not recalled:

* snappyHexMesh: `etc/caseDicts/annotated/snappyHexMeshDict`. `geometry` takes `type box` (`min`,
  `max`) and `type sphere` (`centre`, `radius`); `refinementRegions` takes, per surface,
  `mode inside` with **`level`** (one number) or `mode distance` with **`levels`** as
  `((distance level) ...)` in increasing distance. `type cylinder` (`point1`, `point2`, `radius`) is
  in `etc/templates/closedVolumeRotating/system/blockMeshDict`; both programs build their geometry
  from the same searchable surfaces.
* cfMesh has no annotated dictionary in the install, so its words were read in
  `libmeshLibrary.dll`: `objectRefinements` with the types `box` (`centre`, `lengthX`, `lengthY`,
  `lengthZ`), `sphere` (`centre`, `radius`) and `cone` (`p0`, `p1`, `radius0`, `radius1`; a cylinder
  is a cone of equal radii), each with `cellSize`; and `refinementThickness` in a `localRefinement`
  entry, which is the near-face form.

Both were run on a box duct (`tests/engine/test_mesh_refinement_engine.py`).
"""

from __future__ import annotations

from typing import Any

from stokes.compile.foam import Dict, Entry, Raw, Tuple_, Word
from stokes.mesh.errors import MeshInvalid

#: cfMesh halves an object's cells once more when its size is *exactly* a halving of the base's
#: (measured on FoamWin win.19: a 0.5 mm sphere in 1 mm cells logged octree level 7, 0.25 mm cells;
#: 0.51 mm logged level 6, the 0.5 mm asked for). A thousandth more names the same level. Its
#: `localRefinement` does not do this.
CFMESH_NUDGE = 1.001


def _num(value: float) -> str:
    return f"{value:.12g}"


def _vec(values: Any) -> Tuple_:
    return Tuple_(tuple(Raw(_num(float(v))) for v in values))


def snappy_geometry(regions: tuple[dict[str, Any], ...]) -> tuple[Entry, ...]:
    """The `geometry {}` members of the volume regions. A near-face region adds none: it names a
    surface that is already there."""
    out: list[Entry] = []
    for region in regions:
        shape = region["shape"]
        if shape == "near":
            continue
        if shape == "box":
            body = (Entry("min", _vec(region["min"])), Entry("max", _vec(region["max"])))
        elif shape == "sphere":
            body = (
                Entry("centre", _vec(region["centre"])),
                Entry("radius", Raw(_num(region["radius"]))),
            )
        else:
            body = (  # type: ignore[assignment]  # three entries where the others have two
                Entry("point1", _vec(region["point1"])),
                Entry("point2", _vec(region["point2"])),
                Entry("radius", Raw(_num(region["radius"]))),
            )
        out.append(Entry(str(region["name"]), Dict((Entry("type", Word(shape)), *body))))
    return tuple(out)


def snappy_regions(regions: tuple[dict[str, Any], ...]) -> Dict:
    """`refinementRegions`: one entry per volume, and one per surface with near-face regions.

    Several near-face regions on one surface become one `levels` list. snappyHexMesh wants the
    distances increasing, and a nearer band only means something when it is finer than every band
    beyond it, so one that is not is left out.
    """
    entries: list[Entry] = []
    near: dict[str, list[tuple[float, int]]] = {}
    for region in regions:
        if region["shape"] == "near":
            near.setdefault(str(region["surface"]), []).append(
                (float(region["distance"]), int(region["level"]))
            )
            continue
        entries.append(
            Entry(
                str(region["name"]),
                Dict((Entry("mode", Word("inside")), Entry("level", int(region["level"])))),
            )
        )
    for surface in sorted(near):
        kept: list[tuple[float, int]] = []
        for distance, level in sorted(near[surface], reverse=True):
            if not kept or level > kept[-1][1]:
                kept.append((distance, level))
        levels = Tuple_(tuple(Tuple_((Raw(_num(d)), Raw(str(n)))) for d, n in reversed(kept)))
        entries.append(
            Entry(surface, Dict((Entry("mode", Word("distance")), Entry("levels", levels))))
        )
    return Dict(tuple(entries))


def cfmesh_objects(regions: tuple[dict[str, Any], ...], base: float) -> Dict | None:
    """`objectRefinements`, or None when no volume asks for less than the base size."""
    entries: list[Entry] = []
    for region in regions:
        size = float(region["size"])
        shape = region["shape"]
        if shape == "near" or size >= base:
            continue
        body: list[Entry]
        if shape == "box":
            low, high = region["min"], region["max"]
            centre = [0.5 * (a + b) for a, b in zip(low, high, strict=True)]
            body = [Entry("type", Word("box")), Entry("centre", _vec(centre))] + [
                Entry(f"length{axis}", Raw(_num(b - a)))
                for axis, a, b in zip("XYZ", low, high, strict=True)
            ]
        elif shape == "sphere":
            body = [
                Entry("type", Word("sphere")),
                Entry("centre", _vec(region["centre"])),
                Entry("radius", Raw(_num(region["radius"]))),
            ]
        else:
            radius = Raw(_num(region["radius"]))
            body = [
                Entry("type", Word("cone")),
                Entry("p0", _vec(region["point1"])),
                Entry("p1", _vec(region["point2"])),
                Entry("radius0", radius),
                Entry("radius1", radius),
            ]
        entries.append(
            Entry(
                str(region["name"]),
                Dict((*body, Entry("cellSize", Raw(_num(size * CFMESH_NUDGE))))),
            )
        )
    return Dict(tuple(entries)) if entries else None


def cfmesh_near(snap: Any) -> dict[str, dict[str, Any]]:
    """Surface name -> its near-face region, for `localRefinement`.

    cfMesh has one size and one thickness per patch. Two regions on one boundary, or a region
    coarser than the boundary's own surface size, cannot be written, so each is refused by name.
    """
    found: dict[str, dict[str, Any]] = {}
    asked = {str(s.name): float(s.requested) for s in snap.surfaces}
    for region in snap.refinement_regions:
        if region["shape"] != "near" or float(region["size"]) >= float(snap.base_size):
            continue
        surface = str(region["surface"])
        if surface in found:
            raise MeshInvalid(
                f"cfMesh takes one refinement near {surface!r}; keep one, or choose snappyHexMesh",
                details={"code": "mesh.refinement_unsupported", "surface": surface},
            )
        if 0.0 < asked.get(surface, 0.0) < float(region["size"]):
            raise MeshInvalid(
                f"cfMesh uses one size on and near {surface!r}: give the refinement the surface's "
                f"{asked[surface] * 1000:.4g} mm or less, or choose snappyHexMesh",
                details={"code": "mesh.refinement_unsupported", "surface": surface},
            )
        found[surface] = region
    return found
