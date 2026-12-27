"""`mesh.advise`: which mesher and settings suit the part, why, and the call that applies them.

The one meshing command to start from (ADR-0071), for a person who does not know the meshers and an
agent that has not seen the part. It reads; nothing changes unless `apply` is true, and then it is
one `mesh.configure`, so it is one undo step and one journal record like any other.
"""

from __future__ import annotations

from typing import Any

from stokes.api.registry import CommandContext, ParamDef, command
from stokes.mesh.errors import MeshInvalid

DETAILS = ("coarse", "medium", "fine")


@command(
    "mesh.advise",
    primary=True,  # a step a case is built from
    params=(
        ParamDef(
            "detail",
            "string",
            required=False,
            default="medium",
            description="coarse for a first look, medium, or fine.",
        ),
        ParamDef(
            "part",
            "string",
            required=False,
            description="The part to mesh; default: the one the mesh settings or regions name.",
        ),
        ParamDef(
            "apply",
            "boolean",
            required=False,
            default=False,
            description="Set the mesh settings to the advice (one undo step).",
        ),
    ),
    mutates=False,  # with `apply` it runs mesh.configure, which keeps its own record
)
def mesh_advise(
    ctx: CommandContext, detail: str = "medium", part: str | None = None, apply: bool = False
) -> dict[str, Any]:
    """Look at the part and say how to mesh it: ``{mesher, values, because, cells, instead,
    missing, measured, do, applied, next}``. ``because`` has a sentence for each choice, ``do`` is
    the command that applies it, ``instead`` other meshers and when to take them. ``cells`` is an
    order of magnitude."""
    from stokes.geometry.store import GeometryStore
    from stokes.mesh.advice import advise, measure
    from stokes.mesh.conjugate import region_bodies
    from stokes.mesh.snapshot import _arrays

    if detail not in DETAILS:
        raise MeshInvalid(
            f"detail is one of {', '.join(DETAILS)}; got {detail!r}",
            details={"code": "mesh.invalid", "parameter": "detail"},
        )
    project = ctx.session.require_project()
    bodies = region_bodies(project)
    chosen = _part(project, part, bodies)
    mesh = GeometryStore.of(ctx.session).mesh(str(chosen.id))
    if mesh is None:
        raise MeshInvalid(
            f"{chosen.name!r} is still being built or imported; ask again when it is done",
            details={"code": "mesh.not_ready", "part": str(chosen.id)},
        )
    positions, triangles, _faces = _arrays(mesh)
    if len(triangles) == 0:
        raise MeshInvalid(
            f"{chosen.name!r} has no surface to look at",
            details={"code": "mesh.invalid", "part": str(chosen.id)},
        )
    shape = measure(positions, triangles)
    advice = advise(
        shape,
        detail=detail,
        regions=max(1, len(bodies)),
        turbulent=_turbulent(project),
        stokesmesh=_has_stokesmesh(ctx),
        fills=_can_fill(ctx),
    )
    params = {
        "mesher": advice.mesher,
        "values": {"domain": "part", "domain_part": str(chosen.id), **advice.values},
    }
    applied = False
    if apply:
        ctx.session.execute("mesh.configure", **params)
        applied = True
    return {
        "part": {"id": str(chosen.id), "name": str(chosen.name)},
        "mesher": advice.mesher,
        "values": advice.values,
        "because": advice.because,
        "cells": advice.cells,
        "instead": advice.instead,
        "missing": advice.missing,
        "measured": shape.to_json(),
        "do": {"command": "mesh.configure", "params": params},
        "applied": applied,
        "next": "mesh.precheck, then mesh.generate; mesh.quality says how it came out"
        if applied
        else "run `do`, or ask again with apply: true",
    }


def _part(project: Any, wanted: str | None, bodies: list[Any]) -> Any:  # Any: Project, Node
    """The named part, else the settings', else the first body of a region, else the only part."""
    from stokes.mesh.model import SETTINGS_PATH

    if wanted:
        found = project.find(wanted) or next(
            (n for n in project.nodes() if n.type == "part" and n.name == wanted), None
        )
        if found is None or found.type != "part":
            raise MeshInvalid(f"no part named or id'd {wanted!r}", details={"code": "mesh.invalid"})
        return found
    settings = project.find(SETTINGS_PATH)
    set_part = project.find(str(settings.params.get("domain_part") or "")) if settings else None
    if set_part is not None and set_part.type == "part":
        return set_part
    if bodies:
        return bodies[0][2][0]
    parts = [n for n in project.nodes() if n.type == "part"]
    if len(parts) == 1:
        return parts[0]
    raise MeshInvalid(
        "there is no part to mesh yet"
        if not parts
        else "say which part is the fluid: " + ", ".join(repr(str(p.name)) for p in parts[:20]),
        details={"code": "mesh.no_domain", "parts": [str(p.name) for p in parts[:20]]},
    )


def _turbulent(project: Any) -> bool:  # Any: Project
    from stokes.engines.model import SETTINGS_PATH as SOLVER_PATH

    node = project.find(SOLVER_PATH)
    return node is not None and str(node.params.get("turbulence") or "laminar") != "laminar"


def _host_record(ctx: CommandContext) -> dict[str, Any]:
    """What the host that will mesh says of itself; empty for one nobody can ask."""
    from stokes.mesh.model import SETTINGS_PATH

    settings = ctx.session.require_project().find(SETTINGS_PATH)
    host = str(settings.params.get("host") or "") if settings is not None else ""
    return dict(ctx.session.execute("host.probe", host=host or "local").get("record") or {})


def _can_fill(ctx: CommandContext) -> bool:
    """Whether its StokesMesh fills a volume from a surface mesh (ADR-0072)."""
    record = _host_record(ctx)
    default = record.get("default_install_id")
    return any(
        install.get("id") == default and install.get("mesh_fill") is True
        for install in record.get("installs") or []
    )


def _has_stokesmesh(ctx: CommandContext) -> bool:
    """Whether the host that will mesh has StokesMesh. One nobody can ask counts as without."""
    from stokes.mesh.controls import TOOL

    record = _host_record(ctx)
    default = record.get("default_install_id")
    for install in record.get("installs") or []:
        if install.get("id") == default and (install.get("utilities") or {}).get(TOOL):
            return True
    return bool((record.get("tools") or {}).get(TOOL))
