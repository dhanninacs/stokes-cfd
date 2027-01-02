"""``mesh.use_zones``: run on the mesh a file brought, with its own names (ADR-0070)."""

from __future__ import annotations

from typing import Any

from stokes.api.commands.setup_plan import (
    Plan,
    members_text,
    plan_leave_regions,
    plan_new_region,
    plan_tag,
    plan_tags_group,
    whole_bodies,
)
from stokes.api.registry import CommandContext, ParamDef, command
from stokes.errors import ValidationError
from stokes.geometry.model import BOUNDARY_TYPE
from stokes.mesh.errors import MeshInvalid
from stokes.model.nodes import Node

#: Fluent's zone type -> the boundary kind that means the same.
KINDS = {
    "wall": "wall",
    "shadow": "wall",
    "velocity-inlet": "velocity_inlet",
    "mass-flow-inlet": "mass_flow_inlet",
    "pressure-inlet": "pressure_inlet",
    "pressure-outlet": "pressure_outlet",
    "outflow": "pressure_outlet",
    "symmetry": "symmetry",
}


def _bodies(ctx: CommandContext, ref: str) -> list[Node]:
    from stokes.geometry.store import GeometryStore, parts_under, solid_index
    from stokes.mesh.from_file import facts_of

    node = ctx.session.require_project().get(ref)
    if node.type not in ("part", "group"):
        raise ValidationError(f"{node.path} is a {node.type}, not a part or a group of parts")
    parts = sorted(parts_under(node), key=solid_index)
    store = GeometryStore.of(ctx.session)
    if any(store.status(part.id)["status"] == "importing" for part in [node, *parts]):
        raise MeshInvalid(
            f"{node.name} is still being read; ask again when geometry.info says ready",
            details={"code": "mesh.importing", "node": node.path},
        )
    if not parts or any(facts_of(part) is None for part in parts):
        raise MeshInvalid(
            f"{node.name} did not come from a mesh file: import a Fluent .msh, "
            "a Nastran .nas or .bdf or a CGNS .cgns with geometry.import first",
            details={"code": "mesh.not_a_mesh_file", "node": node.path},
        )
    return parts


@command(
    "mesh.use_zones",
    params=(
        ParamDef(
            "node",
            "string",
            description="The part or group geometry.import made of a mesh file: id or path.",
        ),
    ),
)
def mesh_use_zones(ctx: CommandContext, node: str) -> dict[str, Any]:  # Any: JSON
    """Run on an imported mesh as it is: a region for each of its domains, a boundary for each of
    its named zones (inlets, outlets, walls, symmetry), and the mesher set to the file's own cells.
    One undo step. ``undecided`` lists the zones whose type has no match: they are tagged, and need
    boundary.assign. Give materials and the inlets' values next, then mesh.generate."""
    from stokes.api.commands.mesh import SETTINGS_ID
    from stokes.geometry.selection import Member, ranges_from_ids
    from stokes.geometry.store import GeometryStore
    from stokes.mesh.from_file import MESHER, facts_of
    from stokes.mesh.model import SETTINGS_PATH
    from stokes.physics.conditions.catalogue import kind as condition

    parts = _bodies(ctx, node)
    plan = Plan(ctx, label="use the mesh's own zones")
    store = GeometryStore.of(ctx.session)
    tags = plan_tags_group(plan)
    regions, made, undecided = [], [], []
    for part in parts:
        facts = facts_of(part) or {}
        plan_leave_regions(plan, [part.id], "", None)
        name = plan.unique(_name(facts["name"], "body"), "/regions")
        kind = "solid" if facts["kind"] == "solid" else "fluid"
        region = plan_new_region(plan, name, kind, bodies=whole_bodies([part.id]))
        regions.append({"id": region.id, "name": name, "kind": kind, "part": part.id})
        by_name: dict[tuple[str, str], list[int]] = {}
        for index, face in enumerate(facts["faces"]):
            if int(face["other"]) < 0:  # a wall two bodies share is no boundary of either
                by_name.setdefault((str(face["name"]), str(face["type"])), []).append(index)
        for (zone, zone_type), held in by_name.items():
            word = plan.unique(_name(zone, "side"), region.boundaries, tags)
            members = members_text([Member(part.id, ranges_from_ids(held), store.basis(part))])
            found = KINDS.get(zone_type)
            spec = condition(found) if found is not None else None
            color = spec.color if spec is not None else condition("wall").color
            tag = plan_tag(plan, word, "boundary", members, color)
            if spec is None:
                undecided.append({"tag": tag, "name": word, "type": zone_type})
                continue
            boundary = plan.add(
                region.boundaries, BOUNDARY_TYPE, word, {"kind": spec.id, "tag": tag}
            )
            plan.boundary_changed(boundary)
            made.append({"id": boundary, "name": word, "kind": spec.id, "region": name})
    chosen = {"mesher": MESHER, "domain": "part", "domain_part": parts[0].id}
    settings = plan.project.find(SETTINGS_PATH)
    if settings is None:
        plan.add("/mesh", "mesh_settings", "settings", chosen, SETTINGS_ID)
    else:
        for param, value in chosen.items():
            plan.set(settings.id, param, value)
    plan.push()
    ctx.record(node=node)
    return {
        "regions": regions,
        "boundaries": made,
        "undecided": undecided,
        "cells": sum(int((facts_of(part) or {})["cells"]) for part in parts),
    }


def _name(text: str, fallback: str) -> str:
    from stokes.geometry.files import node_name_for

    return node_name_for(text, fallback)
