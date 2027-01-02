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

from stokes.compile.foam import Dict, Entry, Quoted, Raw, Tuple_, Word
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
        if shape == "body":
            entries_of_file = (
                Entry("type", Word("triSurface")),
                Entry("file", Quoted(body_file(region))),
            )
            out.append(Entry(str(region["name"]), Dict(entries_of_file)))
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


#: The shapes that are not a volume with one cell size, so not an `objectRefinements` entry.
NOT_VOLUMES: tuple[str, ...] = ("near", "body", "slab", "edges", "solution", "directional")


def _cylinder(region: dict[str, Any]) -> list[Entry]:
    """A cylinder as the cone, the hollow cone or the line that cfMesh has."""
    ends = [Entry("p0", _vec(region["point1"])), Entry("p1", _vec(region["point2"]))]
    radius = Raw(_num(region["radius"]))
    if not region["radius"]:
        return [Entry("type", Word("line")), *ends]
    if "inner" not in region:
        radii = [Entry("radius0", radius), Entry("radius1", radius)]
        return [Entry("type", Word("cone")), *ends, *radii]
    inner = Raw(_num(region["inner"]))
    radii = [Entry(f"radius{end}_Outer", radius) for end in "01"]
    radii += [Entry(f"radius{end}_Inner", inner) for end in "01"]
    return [Entry("type", Word("hollowCone")), *ends, *radii]


def cfmesh_objects(regions: tuple[dict[str, Any], ...], base: float) -> Dict | None:
    """`objectRefinements`, or None when no volume asks for less than the base size."""
    entries: list[Entry] = []
    for region in regions:
        size = float(region["size"])
        shape = region["shape"]
        if shape in NOT_VOLUMES or size >= base:
            continue
        body: list[Entry]
        if shape == "box":
            low, high = region["min"], region["max"]
            centre = [0.5 * (a + b) for a, b in zip(low, high, strict=True)]
            body = [Entry("type", Word("box")), Entry("centre", _vec(centre))] + [
                Entry(f"length{axis}", Raw(_num(b - a)))
                for axis, a, b in zip("XYZ", low, high, strict=True)
            ]
        elif shape == "taper":
            body = [
                Entry("type", Word("taperedBox")),
                Entry("p0", _vec(region["point1"])),
                Entry("p1", _vec(region["point2"])),
                Entry("side", _vec(region["side"])),
                Entry("size0", _vec(region["size1"])),
                Entry("size1", _vec(region["size2"])),
            ]
        elif shape == "sphere":
            body = [
                Entry("type", Word("sphere")),
                Entry("centre", _vec(region["centre"])),
                Entry("radius", Raw(_num(region["radius"]))),
            ]
        else:
            body = _cylinder(region)
        entries.append(
            Entry(
                str(region["name"]),
                Dict((*body, Entry("cellSize", Raw(_num(size * CFMESH_NUDGE))))),
            )
        )
    return Dict(tuple(entries)) if entries else None


def body_file(region: dict[str, Any]) -> str:
    """The STL of a part whose inside is refined, in the case's geometry folder."""
    return f"{region['name']}.stl"


def cfmesh_bodies(regions: tuple[dict[str, Any], ...], base: float, folder: str) -> Dict | None:
    """`surfaceMeshRefinement`: everything inside another part (ADR-0070)."""
    entries = [
        Entry(
            str(region["name"]),
            Dict(
                (
                    Entry("surfaceFile", Quoted(f"{folder}/{body_file(region)}")),
                    Entry("cellSize", Raw(_num(float(region["size"]) * CFMESH_NUDGE))),
                    Entry("refineInside", Word("yes")),
                )
            ),
        )
        for region in regions
        if region["shape"] == "body" and float(region["size"]) < base
    ]
    return Dict(tuple(entries)) if entries else None


def cfmesh_slabs(regions: tuple[dict[str, Any], ...], base: float) -> Dict | None:
    """`anisotropicSources`: cells made thin across a plane and back to full size over three times
    the distance they are thin for, or thin one way inside a box (ADR-0070)."""
    entries = []
    for region in regions:
        size = float(region["size"])
        if region["shape"] == "directional" and size < base:
            low, high = region["min"], region["max"]
            box = [Entry("type", Word("box"))]
            box.append(
                Entry("centre", _vec([0.5 * (a + b) for a, b in zip(low, high, strict=True)]))
            )
            for axis, a, b in zip("xyz", low, high, strict=True):
                scale = size / base if axis == region["axis"] else 1.0
                box.append(Entry(f"length{axis.upper()}", Raw(_num(b - a))))
                box.append(Entry(f"scale{axis.upper()}", Raw(_num(scale))))
            entries.append(Entry(str(region["name"]), Dict(tuple(box))))
            continue
        if region["shape"] != "slab" or size >= base:
            continue
        distance = float(region["distance"])
        normal = region.get("normal") or [float(axis == region["axis"]) for axis in "xyz"]
        entries.append(
            Entry(
                str(region["name"]),
                Dict(
                    (
                        Entry("type", Word("gradedPlane")),
                        Entry("origin", _vec(region["centre"])),
                        Entry("normal", _vec(normal)),
                        Entry("scalingFactor", Raw(_num(size / base))),
                        Entry("scalingDistance", Raw(_num(distance))),
                        Entry("gradingDistance", Raw(_num(3.0 * distance))),
                        Entry("bothSides", Word("yes")),
                    )
                ),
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
