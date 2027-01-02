"""Several bodies, each meshed on its own, then coupled across the walls they share (ADR-0070).

snappyHexMesh meshes every body in one run and splits the result (`stokes.mesh.conjugate`), so the
two sides of a wall always have the same faces, one cell size rule and one kind of cell. Here each
body is its own mesh of the cfMesh family: its own type of cells, its own sizes, and layers that
stop at the wall on one side without touching the other. The faces of the two sides need not match;
OpenFOAM's `mappedWall` shares the heat between them by overlap.

**The record is the one a multi-region mesh always had** - `zones`, `interfaces`, `region_patches`,
`default_region` - with one more field, ``apart``: the single-body record of each region, in the
regions' order. Everything that reads a finished multi-region mesh therefore works on this one.

Which faces of a body are a shared wall is `stokes.mesh.conjugate.classify`'s answer, as it is for
the split mesh, and which tagged walls may be shared is `may_be_shared`'s. Headless; numpy only.
"""

from __future__ import annotations

import copy
import dataclasses
from typing import TYPE_CHECKING, Any

from stokes.mesh.errors import MeshInvalid
from stokes.mesh.two_d import TwoD, across, refuse_reserved, swept_two_d

if TYPE_CHECKING:  # pragma: no cover - typing only
    from stokes.api.session import Session
    from stokes.model.nodes import Node
    from stokes.model.project import Project

#: A body's own mesher: the settings' unless the part names one of these.
OWN_MESHERS: tuple[str, ...] = ("same", "cfmesh", "cfmesh_tet", "cfmesh_poly", "swept")


def interface_name(region: str, neighbour: str) -> str:
    """The patch of ``region`` on the wall it shares, as `splitMeshRegions` names it."""
    return f"{region}_to_{neighbour}"


def surface_file(region: str) -> str:
    """Where a region's joined surface is staged; `stokesmesh region-start` puts it in place."""
    return f"constant/geometry/body_{region}.stl"


def body_digests(snap: Any) -> dict[str, str]:
    """Region name -> a hash of all its own mesh follows from: its dictionary, its surface and its
    steps. A body whose hash a finished mesh already has need not be meshed again."""
    import hashlib
    import json

    from stokes.mesh.drivers.cfmesh import body_steps, write

    out = {}
    for zone, body in zip(snap.zones, snap.apart, strict=True):
        made = [write(body), [step["argv"] for step in body_steps(body)]]
        text = json.dumps(made, sort_keys=True)
        out[str(zone.name)] = hashlib.sha1(text.encode("utf-8"), usedforsecurity=False).hexdigest()
    return out


def build_apart_snapshot(  # one read of the tree, in order
    session: Session, settings: Node, mesher: str, *, project: Project | None = None
) -> Any:
    """The record of a mesh made body by body."""
    from stokes.mesh.conjugate import region_bodies
    from stokes.mesh.drivers.cfmesh import SURFACE_FILE
    from stokes.mesh.drivers.snappy import Zone
    from stokes.mesh.refinements import region_records
    from stokes.mesh.snapshot import in_3d

    tree = project if project is not None else session.require_project()
    held = region_bodies(tree)
    names = [name for _node, _kind, _parts, name in held]
    two = _flat(session, settings, mesher, held)
    if two is not None:
        settings = in_3d(settings)
    walls, rest, closed, pairs = _shared_walls(session, settings, tree, held)
    bodies: list[Any] = []
    for index, (_node, kind, parts, name) in enumerate(held):
        single = copy.copy(settings)
        single.params = {**settings.params, "domain_part": str(parts[0].id)}
        largest = parts[0].params.get("body_base_size")
        if float(getattr(largest, "value", largest) or 0.0) > 0.0:
            single.params["base_size"] = largest
        bodies.append(
            _body(
                session,
                single,
                tree,
                _own_mesher(parts[0], mesher),
                fluid=kind != "solid",
                shared={interface_name(name, names[j]): c for j, c in walls[index].items()},
                rest=rest[index],
                closed=closed[index],
            )
        )
    surfaces: dict[str, Any] = {}
    patches: dict[str, tuple[str, ...]] = {}
    for name, body in zip(names, bodies, strict=True):
        shared = {interface_name(name, other) for other in names}
        own_patches = [s for s in body.surfaces if s.name not in shared]
        patches[name] = tuple(str(s.name) for s in own_patches)
        for surface in own_patches:
            surfaces.setdefault(str(surface.name), surface)
    # Only now is every surface known, so a refinement near a boundary is held against all of them
    # and given to the bodies that have it.
    records = region_records(tree, bodies[0].base_size, tuple(surfaces))
    bodies = [
        dataclasses.replace(body, refinement_regions=_reaching(records, body)) for body in bodies
    ]
    boxes = [body.domain_bbox for body in bodies]
    union = (
        *(min(b[i] for b in boxes) for i in range(3)),
        *(max(b[i] for b in boxes) for i in range(3, 6)),
    )
    first = bodies[0]
    if two is not None:
        refuse_reserved(surfaces)

    def merged(field: str) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for body in bodies:
            out.update(getattr(body, field))
        return {k: v for k, v in out.items() if k in surfaces}

    return dataclasses.replace(
        first,
        mesher=mesher,
        surfaces=tuple(surfaces[name] for name in sorted(surfaces)),
        features=(),
        background_min=union[:3],
        background_max=union[3:],
        domain_bbox=union,
        stl_files={
            surface_file(name): body.stl_files[SURFACE_FILE]
            for name, body in zip(names, bodies, strict=True)
        },
        domain_part=str(held[0][2][0].id),
        part_basis="+".join(str(body.part_basis) for body in bodies),
        side_kinds=merged("side_kinds"),
        tag_members=merged("tag_members"),
        tag_digests=merged("tag_digests"),
        layer_counts=merged("layer_counts"),
        surface_areas=merged("surface_areas"),
        surface_targets=merged("surface_targets"),
        surface_triangles=merged("surface_triangles"),
        surface_faces=merged("surface_faces"),
        body_mesh={k: v for body in bodies for k, v in body.body_mesh.items()},
        refinement_regions=records,
        zones=tuple(
            Zone(
                name=name,
                kind="solid" if kind == "solid" else "fluid",
                part=str(parts[0].id),
                file="",
                level_min=0,
                level_max=0,
                inside_point=body.inside_point,
                seeds=(),
            )
            for (_node, kind, parts, name), body in zip(held, bodies, strict=True)
        ),
        default_region=names[-1],
        interfaces=pairs,
        region_patches=patches,
        apart=tuple(bodies),
        two_d={} if two is None else across(two, union),
    )


def _flat(session: Session, settings: Node, mesher: str, held: list[Any]) -> TwoD | None:
    """The 2D settings of bodies meshed as slabs, or None in 3D. They have to be equally thick: one
    cell through each is one cell through all."""
    from stokes.geometry.store import GeometryStore
    from stokes.mesh import snapshot as base
    from stokes.model import registry

    two = swept_two_d(base._params(settings, registry), mesher)
    if two is None:
        return None
    n = two.normal
    spans = []
    for _node, _kind, parts, _name in held:
        swept_two_d({"two_d": "planar"}, _own_mesher(parts[0], mesher))
        mesh = GeometryStore.of(session).mesh(str(parts[0].id))
        if mesh is not None:  # said later, by name
            across_it = base._arrays(mesh)[0].reshape(-1, 3)[:, n]
            spans.append((float(across_it.min()), float(across_it.max())))
    ends = list(zip(*spans, strict=True))
    if ends and max(max(e) - min(e) for e in ends) > 1e-4 * (spans[0][1] - spans[0][0]):
        raise MeshInvalid(
            f"in 2D every body is a slab between the same two planes across {two.plane}; these "
            "differ in thickness or place",
            details={"code": "mesh.invalid", "plane": two.plane},
        )
    return two


def _own_mesher(part: Node, mesher: str) -> str:
    """The mesher a body is made with: its own, or the settings'."""
    own = str(part.params.get("body_mesher") or "same")
    if own not in OWN_MESHERS:
        raise MeshInvalid(
            f"{part.name!r} names the mesher {own!r}; choose {', '.join(OWN_MESHERS)}",
            details={"code": "mesh.invalid", "parameter": "body_mesher"},
        )
    return mesher if own == "same" else own


def as_one(snap: Any, tree: Any) -> Any:  # Any: the record, Project
    """The same bodies as one mesh that is cut apart along their shared walls (shared topology).

    One mesh has one type of cells and one base size, so a body cannot have its own here. Layers
    grow in each flow by itself once the walls are cut, and leave the walls' own points alone.
    """
    if snap.mesher == "swept":
        raise MeshInvalid(
            "a swept mesh has one body; for shared faces choose hex-dominant, tetrahedral or "
            "polyhedral",
            details={"code": "mesh.control_unsupported", "settings": ["shared_faces"]},
        )
    for zone in snap.zones:
        part = tree.find(zone.part)
        size = part.params.get("body_base_size")
        own = str(part.params.get("body_mesher") or "same") != "same"
        if own or float(getattr(size, "value", size) or 0.0) > 0.0:
            raise MeshInvalid(
                f"{part.name!r} has its own mesher or base size, which one mesh for all the bodies "
                "cannot give it: clear them, or mesh each body on its own (separate_bodies)",
                details={"code": "mesh.control_unsupported", "part": str(part.id)},
            )
    return dataclasses.replace(snap, shared_faces=True)


def _reaching(records: tuple[dict[str, Any], ...], body: Any) -> tuple[dict[str, Any], ...]:
    """The refinements that concern one body: a volume may reach any, a near-face band only the
    bodies with that boundary."""
    own = {str(s.name) for s in body.surfaces}
    return tuple(r for r in records if r["shape"] != "near" or r["surface"] in own)


def _skins(
    session: Session,
    tree: Any,
    held: list[Any],
    base_size: float,  # Any: Project, rows
) -> tuple[list[tuple[Any, Any]], list[Any], list[Any], list[dict[int, str]]]:
    """Per body: its surface, the CAD face of every triangle, the rows of triangles another body
    may share (all but openings), and the tag that holds each face of a tagged wall."""
    import numpy as np

    from stokes.geometry.store import GeometryStore
    from stokes.mesh import snapshot as base
    from stokes.mesh.conjugate import ON_SURFACE_FRACTION, may_be_shared
    from stokes.mesh.wall_cuts import cut_along_walls

    store = GeometryStore.of(session)
    meshes: list[tuple[Any, Any]] = []
    ids: list[Any] = []
    for _node, _kind, parts, _name in held:
        mesh = store.mesh(str(parts[0].id))
        if mesh is None:
            raise MeshInvalid(
                f"the body {parts[0].name!r} has no display mesh yet; wait for it",
                details={"code": "mesh.invalid", "part": str(parts[0].id)},
            )
        positions, indices, faces = base._arrays(mesh)
        meshes.append((np.asarray(positions, dtype="float64"), np.asarray(indices).reshape(-1, 3)))
        ids.append(np.asarray(faces).reshape(-1))
    meshes, ids = cut_along_walls(meshes, ids, ON_SURFACE_FRACTION * base_size, base_size)
    able = {str(n.name) for n in tree.nodes() if n.type == "tag" and may_be_shared(tree, n.id)}
    skin: list[Any] = []  # per body, the rows that may be shared
    holder: list[dict[int, str]] = []  # per body, the tag that holds a face
    for index, (_node, _kind, parts, _name) in enumerate(held):
        total = int(np.unique(ids[index]).size)
        tagged = base._tag_faces(tree, parts[0], total, store.basis(parts[0]))[0]
        owner: dict[int, str] = {}
        for tag in sorted(tagged):  # the first tag that claims a face keeps it, as in the mesh
            for face in tagged[tag]:
                owner.setdefault(face, tag)
        closed = {face for face, tag in owner.items() if tag in able}
        fixed = np.fromiter(set(owner) - closed, dtype=ids[index].dtype)
        holder.append({face: tag for face, tag in owner.items() if face in closed})
        skin.append(np.flatnonzero(~np.isin(ids[index], fixed)))
    return meshes, ids, skin, holder


def _shared_walls(
    session: Session, settings: Node, tree: Any, held: list[Any]
) -> tuple[list[dict[int, Any]], list[Any], list[set[str]], tuple[tuple[str, str], ...]]:
    """What the bodies share. Per body: its triangles on each other body's wall ``{index:
    corners}``, the rest of its skin by surface name (openings left out), and the tags that are
    walls. Then the pairs of regions that share a wall, in name order.

    Refuses fluids that touch, bodies that overlap, and a body that meets no other."""
    import numpy as np

    from stokes.mesh import snapshot as base
    from stokes.mesh.conjugate import (
        MIN_SHARED,
        MIN_SHARED_AREA,
        STRAY_SHARE,
        _area,
        classify,
        columns_of,
    )
    from stokes.mesh.overlap import shared_space
    from stokes.model import registry

    base_size = float(base._params(settings, registry)["base_size"])
    meshes, ids, skin, holder = _skins(session, tree, held, base_size)
    columns = columns_of(meshes, base_size)
    verdicts = classify(meshes, skin, base_size, columns)

    walls: list[dict[int, Any]] = [{} for _ in held]
    pairs: set[tuple[str, str]] = set()
    for index, (is_interface, neighbour) in enumerate(verdicts):
        positions, triangles = meshes[index]
        corners = positions[triangles[skin[index]]]
        for other in shared_space(corners, neighbour, index, columns, base_size):
            both = [held[index][2][0], held[other][2][0]]
            raise MeshInvalid(
                f"the bodies {both[0].name!r} and {both[1].name!r} overlap: move one until they "
                "only touch, or cut it out of the other (Combine, Subtract)",
                details={"code": "mesh.bodies_overlap", "parts": [str(p.id) for p in both]},
            )
        for other in np.unique(neighbour[is_interface]).tolist():
            facing = corners[is_interface & (neighbour == other)]
            few = len(facing) < max(MIN_SHARED, STRAY_SHARE * int(is_interface.sum()))
            if few and _area(facing) < MIN_SHARED_AREA * _area(positions[triangles]):
                continue
            walls[index][int(other)] = facing
    for index, found in enumerate(walls):
        for other in list(found):
            if index not in walls[other]:
                del found[other]  # one side only is a stray, not a wall
                continue
            if held[index][1] != "solid" and held[other][1] != "solid":
                pair = [held[index][3], held[other][3]]
                raise MeshInvalid(
                    f"the fluids {pair[0]!r} and {pair[1]!r} touch; two fluids need a solid "
                    "wall between them, or one region",
                    details={"code": "mesh.fluids_touch", "regions": pair},
                )
            pairs.add((min(held[index][3], held[other][3]), max(held[index][3], held[other][3])))
        if not found:
            part = held[index][2][0]
            raise MeshInvalid(
                f"the body {part.name!r} shares no wall with another body: leave it out of the "
                "simulation, or check that the bodies meet",
                details={"code": "mesh.region_apart", "part": str(part.id)},
            )
    rest: list[Any] = []
    for index, found in enumerate(walls):
        positions, triangles = meshes[index]
        is_interface, neighbour = verdicts[index]
        left = skin[index][~(np.isin(neighbour, list(found)) & is_interface)]
        held_by = np.array([holder[index].get(int(f), "unassigned") for f in ids[index][left]])
        rest.append({str(n): positions[triangles[left[held_by == n]]] for n in np.unique(held_by)})
    return walls, rest, [set(tags.values()) for tags in holder], tuple(sorted(pairs))


def _body(
    session: Session,
    settings: Node,
    tree: Any,  # Any: Project
    mesher: str,
    *,
    fluid: bool,
    shared: dict[str, Any],  # Any: numpy corners
    rest: dict[str, Any],
    closed: set[str],
) -> Any:
    """One body's own record: its tagged surfaces, the walls it shares, and what is left."""
    import numpy as np

    from stokes.geometry.export import MAX_STAGED_BYTES, Solid, ascii_stl_size, ascii_stl_text
    from stokes.mesh.drivers.cfmesh import SURFACE_FILE
    from stokes.mesh.drivers.snappy import GEOMETRY_DIR, Surface
    from stokes.mesh.layers import inherit_layers
    from stokes.mesh.sizing import surface_target
    from stokes.mesh.snapshot import build_snappy_snapshot

    snap = build_snappy_snapshot(session, settings, project=tree, regions=())
    local: dict[str, Any] = next(iter(snap.body_mesh.values()), {})
    size = surface_target(
        boundary_size=None,
        body_size=local.get("size"),
        surface_size=float(snap.surface_size),
        base_size=float(snap.base_size),
        patch_type="wall",
    )
    openings = {str(s.name) for s in snap.surfaces} - {"unassigned"} - closed
    kept = [s for s in snap.surfaces if s.name in openings or s.name in rest]
    walls = [
        Surface(
            name=name,
            file="",
            region=name,
            patch_type="wall",
            level_min=0,
            level_max=0,
            requested=size,
        )
        for name in sorted(shared)
    ]
    counts = {n: c for n, c in snap.layer_counts.items() if n in openings or n in rest}
    if not fluid and "layers" not in local:
        counts = {}  # a solid has no flow to resolve; its own count still counts
    layers = inherit_layers(tree, tree.find(snap.domain_part)) if fluid else None
    if layers:
        # The flow's side of a shared wall is a wall like any other; the solid's side needs none.
        counts.update(dict.fromkeys(shared, layers))
    solids = {**shared, **rest}
    staged = [snap.stl_files[f"{GEOMETRY_DIR}/{s.file}"] for s in kept if s.name in openings]
    total = sum(ascii_stl_size(len(corners)) for corners in solids.values()) + sum(map(len, staged))
    if total > MAX_STAGED_BYTES:
        raise MeshInvalid(
            f"the surface of one body would be {total / 1048576:.1f} MiB, over the "
            f"{MAX_STAGED_BYTES / 1048576:.1f} MiB the agent can stage; use a larger base size",
            details={"code": "mesh.too_large_to_stage", "part": str(snap.domain_part)},
        )
    staged += [
        ascii_stl_text(
            Solid(name=name, corners=np.asarray(corners, dtype="float32"), faces=len(corners))
        )
        for name, corners in solids.items()
        if len(corners)
    ]
    return dataclasses.replace(
        snap,
        mesher=mesher,
        surfaces=(*kept, *walls),
        layer_counts=counts,
        stl_files={SURFACE_FILE: "".join(staged)},
    )
