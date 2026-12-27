"""Periodic sides: two boundaries of kind ``cyclic`` that name each other as partners.

The mesher makes them as plain patches; `stokesmesh pair-sides` then matches the faces of one to
those of the other and makes them OpenFOAM's `cyclic` pair. The sides must have the same faces,
which a sweep from one to the other always gives, and a mesh of a body that repeats a whole number
of cells usually does; the tool says so by name when they do not (ADR-0070). Standard library only.
"""

from __future__ import annotations

from typing import Any

from stokes.mesh.controls import TOOL
from stokes.mesh.errors import MeshInvalid

KIND = "cyclic"


def periodic_pairs(project: Any, patches: set[str]) -> list[list[str]]:  # Any: Project
    """The pairs of patch names, each in name order; refuses a side whose partner is not one."""
    sides: dict[str, tuple[Any, str]] = {}
    for node in project.nodes():
        if node.type != "boundary" or node.params.get("kind") != KIND:
            continue
        tag = project.find(str(node.params.get("tag") or ""))
        if tag is not None and str(tag.name) in patches:
            sides[str(node.id)] = (node, str(tag.name))
    pairs: set[tuple[str, str]] = set()
    for own, (node, name) in sides.items():
        other = sides.get(str(node.params.get("partner") or ""))
        if other is None or str(other[0].params.get("partner") or "") != own or other[1] == name:
            raise MeshInvalid(
                f"the periodic side {node.name!r} needs a partner on this mesh that names it back",
                details={"code": "mesh.invalid", "boundary": str(node.name)},
            )
        pairs.add((min(name, other[1]), max(name, other[1])))
    return [list(pair) for pair in sorted(pairs)]


def pair_steps(pairs: list[list[str]]) -> list[dict[str, Any]]:
    """One step per pair, after everything else has changed the mesh."""
    return [
        {
            "name": f"pairSides{number}",
            "argv": [TOOL, "pair-sides", ".", "--patches", ",".join(pair)],
            "timeout_s": 900,
        }
        for number, pair in enumerate(pairs, start=1)
    ]


def paired_types(types: dict[str, str], controls: dict[str, Any]) -> dict[str, str]:
    """The patch types of the finished mesh: a paired side is `cyclic`."""
    paired = {name for pair in controls.get("periodic", []) for name in pair}
    return {name: KIND if name in paired else kind for name, kind in types.items()}
