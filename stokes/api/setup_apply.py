"""A set-up template's plan, applied as one undo step (ADR-0022 addendum).

The plan (``stokes.api.setup_templates.plan_of``, edited by the user) is carried out with the
commands a person would use: ``mesh.body_role``, ``region.assign``, ``boundary.assign``,
``solve.configure``, ``mesh.configure`` and ``monitor.create``, inside one group of the undo stack.
Each checks its own values, so a plan is held to the same rules as the panels, and a refusal
anywhere takes back what came before it.

New nodes get ids made from ``seed``, so a journal that replays the plan makes the same ones.

Headless: the commands and the model.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from stokes.api.setup_saved import JSON, TemplateError
from stokes.api.setup_templates import free_name, material_of, missing
from stokes.model.ids import stable_id

if TYPE_CHECKING:
    from stokes.api.session import Session

_MONITOR_SETTINGS = ("field", "operation", "stop", "tolerance", "window")


def apply_plan(session: Session, plan: JSON, seed: str) -> JSON:
    """Do what the plan says. Refused, with nothing changed, while it is incomplete."""
    _check_shape(plan)
    left = missing(plan)
    if left:
        raise TemplateError(
            f"the set-up is not complete: {left[0]}",
            code="template.incomplete",
            details={"missing": left},
        )
    project = session.require_project()
    with session.undo.grouped(f"Set up: {plan.get('label') or 'template'}", project):
        _bodies(session, plan, seed)
        made = _boundaries(session, plan, seed)
        settings = {s["name"]: s["value"] for s in plan.get("settings") or []}
        if settings:
            session.execute("solve.configure", values=settings)
        mesh = {m["name"]: m["value"] for m in plan.get("mesh") or []}
        mesher = mesh.pop("mesher", None)
        if mesh or mesher:
            named = {"mesher": str(mesher)} if mesher else {}
            session.execute("mesh.configure", values=mesh, **named)
        monitors = _monitors(session, plan, made, seed)
    return {"boundaries": made, "monitors": monitors}


def _check_shape(plan: JSON) -> None:
    """The plan comes back from a client: what is read later has to be there."""

    def entries(key: str, *names: str) -> bool:
        found = plan.get(key) or []
        return isinstance(found, list) and all(
            isinstance(e, dict) and all(n in e for n in names) for e in found
        )

    ok = (
        isinstance(plan.get("bodies"), dict)
        and entries("boundaries", "name", "kind", "faces", "values")
        and entries("settings", "name", "value")
        and entries("mesh", "name", "value")
        and entries("monitors", "kind")
        and entries("materials", "body")
    )
    for entry in plan.get("boundaries") or [] if ok else []:
        values, faces = entry["values"], entry["faces"]
        ok = ok and isinstance(values, list) and all("name" in dict(v) for v in values)
        ok = ok and isinstance(faces, list)
        ok = ok and all(isinstance(m, dict) and {"part", "faces"} <= set(m) for m in faces)
    if not ok:
        raise TemplateError("that is not a plan; take one from template.preview and edit it")


def _bodies(session: Session, plan: JSON, seed: str) -> None:
    """The fluid's body, and the material of each."""
    bodies = plan["bodies"]
    session.execute("mesh.body_role", part=bodies["fluid"], role="fluid")
    for entry in plan.get("materials") or []:
        role, part = str(entry["body"]), bodies.get(entry["body"])
        if part is None:
            continue
        material = entry.get("material") or _new_material(session, entry, role, seed)
        held = material_of(session.require_project(), part)
        if held is None or held.id != material:
            # A body in no region yet goes to the one named after its role, made when missing.
            named = {"name": role} if held is None else {}
            session.execute(
                "region.assign",
                material=material,
                target=[part],
                **named,
                node_id=stable_id("n", f"{seed}/region/{role}"),
                tag_node_id=stable_id("n", f"{seed}/region_tag/{role}"),
            )


def _new_material(session: Session, entry: JSON, role: str, seed: str) -> str:
    group = session.require_project().find("/physics/materials")
    taken = {c.name for c in group.children} if group is not None else set()
    kind = "solid" if role == "solid" else "fluid"
    made = session.execute(
        "material.create",
        name=free_name(str(entry.get("name") or role), taken),
        kind=kind,
        template=str(entry.get("template") or ("solid" if kind == "solid" else "liquid")),
        node_id=stable_id("n", f"{seed}/material/{role}"),
    )
    return str(made["id"])


def _boundaries(session: Session, plan: JSON, seed: str) -> dict[str, str]:
    """Assign each boundary of the plan; the nodes' ids by role."""
    made: dict[str, str] = {}
    for entry in plan["boundaries"]:
        if not entry.get("include", True):
            continue
        role = str(entry.get("role") or entry["name"])
        done = session.execute(
            "boundary.assign",
            target=_free_faces(session, entry["faces"]) or entry["faces"],
            kind=entry["kind"],
            values={
                v["name"]: v["value"] for v in entry["values"] if v.get("value") not in (None, "")
            },
            name=entry["name"],
            region=_region_of(session, str(entry["faces"][0]["part"])),
            node_id=stable_id("n", f"{seed}/boundary/{role}"),
            tag_node_id=stable_id("n", f"{seed}/tag/{role}"),
        )
        made[role] = str(done["boundary"]["id"])
    return made


def _region_of(session: Session, part: str) -> str | None:
    """The region a body is in: a heated face of the solid is the solid's, not the fluid's."""
    from stokes.api.commands.setup_plan import bodies_of, ref_node, region_nodes

    project = session.require_project()
    for region in region_nodes(project):
        if part in bodies_of(ref_node(project, region, "tag", "tag")):
            return str(region.id)
    return None


def _free_faces(session: Session, faces: list[Any]) -> str | None:  # Any: JSON members
    """The boundary tag that holds exactly ``faces``; else None, with the faces taken out of the
    tags that hold some of them: a face is in one boundary."""
    from stokes.api.commands.setup_plan import stored_members
    from stokes.geometry.carry import tags_of

    wanted = {(str(m["part"]), int(i)) for m in faces for i in m["faces"]}
    for tag in list(tags_of(session.require_project())):
        if tag.params.get("kind") != "boundary":
            continue
        held = {
            (member.part, int(i))
            for member in stored_members(tag)
            if member.faces is not None
            for i in member.ids(None)
        }
        if held == wanted:
            return str(tag.id)
        both = held & wanted
        if both:
            members = [
                {"part": part, "faces": sorted(i for p, i in both if p == part)}
                for part in sorted({p for p, _ in both})
            ]
            session.execute("tag.remove", tag=tag.id, members=members)
    return None


def _monitors(session: Session, plan: JSON, made: dict[str, str], seed: str) -> list[str]:
    """The monitors whose boundaries the plan kept; their names."""
    out: list[str] = []
    for entry in plan.get("monitors") or []:
        on = [str(role) for role in entry.get("on") or []]
        if not entry.get("include", True) or any(role not in made for role in on):
            continue
        group = session.require_project().find("/monitors")
        taken = {c.name for c in group.children} if group is not None else set()
        name = free_name(str(entry.get("name") or entry["kind"]), taken)
        params = {key: entry[key] for key in _MONITOR_SETTINGS if key in entry}
        if on:
            params["boundaries"] = [made[role] for role in on]
        session.execute(
            "monitor.create",
            kind=str(entry["kind"]),
            name=name,
            node_id=stable_id("n", f"{seed}/monitor/{name}"),
            **params,
        )
        out.append(name)
    return out
