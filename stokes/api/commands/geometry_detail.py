"""``geometry.surface_detail``: how finely a part's curved faces are cut into triangles (ADR-0070).

What is shown and what a mesher follows is a part's triangulated surface, not its exact shape. Cells
smaller than its flats reproduce the flats, so a finely meshed pipe comes out many-sided. A part
with an exact shape can be cut again at any time; its faces, tags and set-up stay as they are.
"""

from __future__ import annotations

from typing import Any

from stokes.api.commands.geometry import _current, _styled_nodes
from stokes.api.registry import CommandContext, ParamDef, command
from stokes.errors import ValidationError
from stokes.model.commands import Command, Composite, SetParam

#: Flats round a circle at each detail, at least (measured; a circle on a small part gets more).
ROUND = {"standard": 60, "fine": 120, "finest": 240}


@command(
    "geometry.surface_detail",
    params=(
        ParamDef(
            "nodes",
            "array",
            description="Parts, or groups of parts: node ids or paths.",
        ),
        ParamDef(
            "detail",
            "string",
            description="standard: about 60 flats round a circle. fine: 120. finest: 240.",
        ),
    ),
)
def geometry_surface_detail(ctx: CommandContext, nodes: list[Any], detail: str) -> dict[str, Any]:
    """Cut the curved faces of parts into more, smaller triangles before meshing with small cells,
    or fewer again. One undo step.

    The surface is made again in the background: `geometry.info` says `ready` and
    `geometry.ready` is emitted when it is there, and `mesh.generate` waits for it or says so.
    A part read from a mesh file has no exact shape to cut again, and a body made with Create has a
    resolution of its own; both are named under `cannot`.
    """
    from stokes.geometry.store import can_refacet

    if not nodes or not all(isinstance(ref, str) and ref for ref in nodes):
        raise ValidationError("give node ids or paths of parts, or of groups of parts")
    if detail not in ROUND:
        raise ValidationError(
            f"detail is one of {', '.join(ROUND)}; got {detail!r}", details={"detail": detail}
        )
    project = ctx.session.require_project()
    parts = [n for n in _styled_nodes(project, list(nodes)) if n.type == "part"]
    able = [n for n in parts if can_refacet(n)]
    cannot = [
        {
            "node": n.path,
            "why": "it came from a mesh file, whose triangles are all there is"
            if n.params.get("family") == "mesh"
            else "it is an implicit body: set the resolution of the operation that makes it",
        }
        for n in parts
        if not can_refacet(n)
    ]
    if not able:
        why = f": {cannot[0]['why']}" if cannot else ""
        raise ValidationError(
            f"none of these is a part with an exact shape{why}", details={"cannot": cannot}
        )
    changed = [n for n in able if _current(project, n, "surface_detail") != detail]
    if changed:
        steps: list[Command] = [SetParam(n.id, "surface_detail", detail) for n in changed]
        ctx.session.undo.push(
            Composite(label=f"set the surface detail of {len(steps)} part(s)", commands=steps),
            project,
        )
        for n in changed:
            ctx.session.emit("node.changed", node_id=n.id, path=n.path, param="surface_detail")
    return {
        "detail": detail,
        "flats_round_a_circle": ROUND[detail],
        "changed": [n.path for n in changed],
        "unchanged": [n.path for n in able if n not in changed],
        "cannot": cannot,
    }
