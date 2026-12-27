"""Bodies meshed by themselves and put into the main mesh (ADR-0070 addendum): a wing in a tunnel, a
sensor in a duct, with a mesh and layers of its own.

What overset meshes are used for, without a solver that interpolates between meshes: `stokesmesh
insert` takes the main mesh's cells out where the body goes and fills the gap, so the result is one
mesh. The body is a small volume of fluid round the thing itself (its own part, whose outside goes
away) and is placed by a `place` change (`stokes.mesh.edits`): moved, turned, as often as wanted.
**The body's mesh is made once**: when only its place changes, the finished job's is used again.
"""

from __future__ import annotations

import copy
import dataclasses
from typing import TYPE_CHECKING, Any

from stokes.mesh.errors import MeshInvalid

if TYPE_CHECKING:  # pragma: no cover - typing only
    from stokes.api.session import Session
    from stokes.model.nodes import Node

#: The types that can: programs that read `system/meshDict` and one joined surface.
MESHERS = ("cfmesh", "cfmesh_tet", "cfmesh_poly")
#: The name the main mesh has while the bodies are made in its place.
MAIN = "around"


@dataclasses.dataclass(frozen=True)
class Placed:
    """One body: its region's name, its part, the patch that goes away, and its own record."""

    name: str
    part: str
    outer: str
    snap: Any  # Any: SnappySnapshot


def refuse(why: str, *settings: str) -> MeshInvalid:
    return MeshInvalid(
        why, details={"code": "mesh.control_unsupported", "settings": list(settings or ("place",))}
    )


def bodies_of(
    session: Session, settings: Node, tree: Any, records: list[dict[str, Any]], snap: Any
) -> tuple[Placed, ...]:  # Any: Project, SnappySnapshot
    """The own record of every body the changes place, each once however often it is placed."""
    from stokes.mesh.apart import _own_mesher
    from stokes.mesh.snapshot import build_cfmesh_snapshot

    wanted = [r for r in records if r["kind"] == "place"]
    if not wanted:
        return ()
    if snap.mesher not in MESHERS or snap.two_d or getattr(snap, "zones", ()):
        raise refuse(
            "a body is placed in a 3D mesh of one flow with the hex-dominant, tetrahedral or "
            "polyhedral type (cfMesh); choose one of them"
        )
    out: dict[str, Placed] = {}
    for record in wanted:
        part = tree.find(record["body"])
        if str(part.id) == str(snap.domain_part):
            raise refuse(f"{part.name!r} is what is meshed; it cannot be placed in itself")
        mesher = _own_mesher(part, str(snap.mesher))
        if mesher not in MESHERS:
            raise refuse(f"{part.name!r} has a mesher of its own that cannot be placed: {mesher}")
        single = copy.copy(settings)
        single.params = {
            **settings.params,
            "domain_part": str(part.id),
            "mesher": mesher,
            "accept_unassigned": True,  # its outside needs no name: it goes away
        }
        largest = part.params.get("body_base_size")
        if float(getattr(largest, "value", largest) or 0.0) > 0.0:
            single.params["base_size"] = largest
        own = build_cfmesh_snapshot(session, single, mesher, project=tree, regions=())
        names = {str(s.name) for s in own.surfaces}
        if record["outer"] not in names:
            raise refuse(
                f"{part.name!r} has no face in {record['outer']!r}: name the boundary that is its "
                f"whole outside. It has {', '.join(sorted(names))}",
                "tag",
            )
        had = out.get(record["name"])
        if had is not None and had.outer != record["outer"]:
            raise refuse(f"{part.name!r} is placed twice with another outside: use one", "tag")
        out[record["name"]] = Placed(record["name"], str(part.id), record["outer"], own)
    return tuple(out.values())


def digests(placed: tuple[Placed, ...]) -> dict[str, str]:
    """Region name -> a hash of all the body's own mesh follows from. Its place is not in it."""
    import hashlib
    import json

    from stokes.mesh.drivers.cfmesh import body_steps, write

    out = {}
    for body in placed:
        made = [write(body.snap), [step["argv"] for step in body_steps(body.snap)]]
        text = json.dumps(made, sort_keys=True).encode("utf-8")
        out[body.name] = hashlib.sha1(text, usedforsecurity=False).hexdigest()
    return out
