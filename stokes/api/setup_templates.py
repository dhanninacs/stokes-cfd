"""Set-up templates: the list, and a plan for the body at hand (ADR-0022 addendum).

Three steps, so that nothing is ever set behind the person's back:

1. :func:`plan_of` turns a template (``stokes.physics.conditions.templates.SETUPS``, or one the
   user saved, ``stokes.api.setup_saved``) into a plan for this project: every setting with its
   reason, every boundary with the faces it would take and why those, the mesh size and what it
   was counted across, the monitors. What only the user knows is null and listed under
   ``missing``.
2. The client shows the plan and the user edits it. It is JSON and holds everything that will be
   done.
3. ``stokes.api.setup_apply`` does it, as one undo step.

Headless: the model and the parts' display meshes; numpy inside ``stokes.geometry.placement`` only.
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from typing import TYPE_CHECKING

from stokes.api import setup_saved
from stokes.api.setup_saved import JSON, TemplateError
from stokes.errors import ValidationError
from stokes.geometry import placement
from stokes.physics.conditions.templates import SETUPS, Place, Setup

if TYPE_CHECKING:
    from stokes.api.session import Session
    from stokes.model.nodes import Node
    from stokes.model.project import Project

_FLUID_NAME = re.compile(r"fluid|coolant|air|water|domain|flow", re.IGNORECASE)
MATERIAL_NAMES = {"gas": "air", "liquid": "water", "solid": "aluminium"}


def templates() -> list[JSON]:
    """The built-in set-ups, then the user's own."""
    built_in: list[JSON] = [
        {"id": s.id, "label": s.label, "summary": s.summary, "own": False, "solid": s.solid}
        for s in SETUPS
    ]
    return built_in + setup_saved.entries()


def find(ident: str) -> tuple[Setup, JSON]:
    """The template and, for one of the user's, the document it was read from."""
    if ident.startswith(setup_saved.PREFIX):
        saved = setup_saved.read(ident[len(setup_saved.PREFIX) :])
        return setup_saved.parsed(ident, saved), saved
    for setup in SETUPS:
        if setup.id == ident:
            return setup, {}
    raise TemplateError(
        f"there is no template {ident!r}; template.list has them", code="template.not_found"
    )


# ---------------------------------------------------------------- the plan


def plan_of(session: Session, ident: str, fluid: str | None, solid: str | None) -> JSON:
    """The plan of a template for the project's bodies as they are now."""
    setup, saved = find(ident)
    project = session.require_project()
    bodies = _bodies(session, setup, fluid, solid)
    up = _up(setup)
    boundaries = [_boundary(project, setup, saved, p, bodies, up) for p in setup.places]
    spec = project.registry.get("solver_settings")
    plan: JSON = {
        "template": setup.id,
        "label": setup.label,
        "bodies": {role: None if b is None else b["id"] for role, b in bodies.items()},
        "choices": [{"id": n.id, "name": n.name} for n in project.nodes() if n.type == "part"],
        "materials": _materials(project, setup, bodies),
        "settings": [
            {
                "name": s.name,
                "label": spec.param(s.name).label or s.name,
                "choices": _engines() if s.name == "engine" else _plain(spec.param(s.name).choices),
                "value": s.value,
                "why": s.why,
            }
            for s in setup.settings
        ],
        "boundaries": boundaries,
        "mesh": _mesh(setup, saved, bodies, boundaries),
        "monitors": _monitors(setup, saved),
    }
    plan["missing"] = missing(plan)
    return plan


def _plain(choices: Sequence[str] | None) -> list[JSON]:
    return [{"id": c, "label": c} for c in choices or ()]


def _engines() -> list[JSON]:
    from stokes.engines.catalogue import ENGINES

    return [{"id": e.id, "label": e.label} for e in ENGINES if e.built]


def _meshers() -> list[JSON]:
    from stokes.mesh.catalogue import MESHERS

    return [{"id": m.id, "label": m.label} for m in MESHERS if m.built]


def missing(plan: JSON) -> list[str]:
    """What the plan still needs, in words; empty when it can be applied."""
    out = []
    if not plan["bodies"].get("fluid"):
        out.append("Choose the body the fluid fills")
    if "solid" in plan["bodies"] and not plan["bodies"]["solid"]:
        out.append("Choose the solid body")
    for entry in plan["boundaries"]:
        if not entry.get("include", True):
            continue
        if not entry.get("faces"):
            out.append(f"Pick the faces of {entry['name']}")
        out += [
            f"Give {entry['name']} its {str(v.get('label') or v['name']).lower()}"
            for v in entry["values"]
            if v.get("required") and v.get("value") in (None, "")
        ]
    return out


def _up(setup: Setup) -> placement.Vector:
    """Against the template's gravity, else +z."""
    gravity = next((s.value for s in setup.settings if s.name == "gravity"), None)
    if isinstance(gravity, list) and len(gravity) == 3 and any(gravity):
        size = math.sqrt(sum(float(g) ** 2 for g in gravity))
        return (-gravity[0] / size, -gravity[1] / size, -gravity[2] / size)
    return (0.0, 0.0, 1.0)


# ---------------------------------------------------------------- the bodies


def _simulated(project: Project) -> list[Node]:
    return [
        n for n in project.nodes() if n.type == "part" and n.params.get("simulate", True) is True
    ]


def default_fluid(project: Project) -> Node | None:
    """The fluid's body: the mesh settings' own, else one named like a fluid, else the only one."""
    parts = _simulated(project)
    settings = project.find("/mesh/settings")
    domain = str(settings.params.get("domain_part") or "") if settings is not None else ""
    for part in parts:
        if part.id == domain or (not domain and _FLUID_NAME.search(part.name)):
            return part
    return parts[0] if len(parts) == 1 else None


def _bodies(
    session: Session, setup: Setup, fluid: str | None, solid: str | None
) -> dict[str, JSON | None]:
    """The fluid's body, and the solid's for a template that has one; None where the person has to
    say which."""
    project = session.require_project()
    chosen = _named(project, fluid) or default_fluid(project)
    found: dict[str, JSON | None] = {"fluid": body_of(session, chosen)}
    if setup.solid:
        others = [p for p in _simulated(project) if p is not chosen]
        other = _named(project, solid) or (others[0] if len(others) == 1 else None)
        found["solid"] = body_of(session, other)
    return found


def _named(project: Project, ref: str | None) -> Node | None:
    if not ref:
        return None
    node = project.get(ref)
    if node.type != "part":
        raise ValidationError(f"{node.path} is not a body", details={"parameter": "fluid"})
    return node


def body_of(session: Session, node: Node | None) -> JSON | None:
    """A part with its ``shape`` (its faces and size; empty while its surface is not there)."""
    from stokes.geometry.store import GeometryStore

    if node is None:
        return None
    mesh = GeometryStore.of(session).mesh(node.id)
    shape = placement.read_body(mesh) if mesh is not None else placement.Body((), (0.0, 0.0, 0.0))
    return {"id": node.id, "name": node.name, "shape": shape}


# ---------------------------------------------------------------- the boundaries


def _boundary(
    project: Project,
    setup: Setup,
    saved: JSON,
    place: Place,
    bodies: dict[str, JSON | None],
    up: placement.Vector,
) -> JSON:
    """One boundary of the plan: its kind, the faces found for it and its values."""
    body = bodies.get(place.body)
    found = placement.Found((), "choose its body first")
    if body is not None and body["shape"].faces:
        where = saved.get("where")
        spots = where.get(place.name) if isinstance(where, dict) else None
        found = (
            setup_saved.find_like(body["shape"], spots)
            if saved
            else placement.find(place.rule, body["shape"], up)
        )
    ids = [f.id for f in found.faces]
    return {
        "name": _free_name(project, place.name),
        "role": place.name,
        "kind": place.kind,
        "include": True,
        "body": place.body,
        "faces": [{"part": body["id"], "faces": ids}] if body is not None and ids else [],
        "count": len(ids),
        "why": found.why,
        "width": min((f.width for f in found.faces), default=0.0),
        "values": _values(project, setup, place),
    }


def _values(project: Project, setup: Setup, place: Place) -> list[JSON]:
    """The boundary's values as the person reads and edits them. With energy on, an outlet's
    backflow temperature is asked for too: the model's own default is nobody's number."""
    from stokes.units import dimension

    spec = project.registry.get("boundary")
    given = list(place.values)
    energy = any(s.name == "energy" and s.value for s in setup.settings)
    if energy and place.kind == "pressure_outlet" and "backflow_temperature" not in dict(given):
        given.append(("backflow_temperature", None))
    out = []
    for name, value in given:
        param = spec.param(name)
        quantity = param.kind == "quantity" and bool(param.dimension)
        out.append(
            {
                "name": name,
                "label": param.label or name,
                "unit": dimension(str(param.dimension)).si_unit if quantity else "",
                "choices": _plain(param.choices),
                "value": value,
                "required": value is None,
            }
        )
    return out


def _free_name(project: Project, name: str) -> str:
    from stokes.api.commands.setup_plan import boundary_nodes

    return free_name(name, {b.name for b in boundary_nodes(project)})


def free_name(name: str, taken: set[str]) -> str:
    """``name``, or ``name_2``, ``name_3``... when it is taken."""
    made, number = name, 2
    while made in taken:
        made, number = f"{name}_{number}", number + 1
    return made


# ---------------------------------------------------------------- materials, mesh, monitors


def _materials(project: Project, setup: Setup, bodies: dict[str, JSON | None]) -> list[JSON]:
    """The material of each body: the one it has, else a new one from a built-in record."""
    out = []
    for role, body in bodies.items():
        held = material_of(project, body["id"]) if body is not None else None
        kind = "solid" if role == "solid" else setup.fluid
        out.append(
            {
                "body": role,
                "material": None if held is None else held.id,
                "template": None if held is not None else kind,
                "name": held.name if held is not None else MATERIAL_NAMES[kind],
                "why": "the body has it" if held is not None else "a new material; change it here",
            }
        )
    return out


def material_of(project: Project, part: str) -> Node | None:
    """The material of the region a body is in."""
    from stokes.api.commands.setup_plan import bodies_of, ref_node, region_nodes

    for region in region_nodes(project):
        if part in bodies_of(ref_node(project, region, "tag", "tag")):
            return ref_node(project, region, "material", "material")
    return None


def _mesh(
    setup: Setup, saved: JSON, bodies: dict[str, JSON | None], boundaries: list[JSON]
) -> list[JSON]:
    """The mesher and the cell size, with what the size was counted across."""
    body = bodies["fluid"]
    if body is None or not body["shape"].faces:
        return []
    shape: placement.Body = body["shape"]
    smallest = min(shape.size)
    kept = saved.get("mesh")
    share = kept.get("share") if isinstance(kept, dict) else None
    if isinstance(share, int | float) and 0 < share < 1:
        size, why = smallest * share, "the same share of the body as in your template"
    else:
        across = next((b["width"] for b in boundaries if b["role"] == setup.across), 0.0)
        what = f"across {setup.across}" if across > 0 else "across the body"
        size, why = (across or smallest) / setup.cells, f"{setup.cells} cells {what}"
    block = shape.box and not setup.solid
    return [
        {
            "name": "mesher",
            "label": "Mesher",
            "value": "blockmesh" if block else "snappy",
            "choices": _meshers(),
            "unit": "",
            "why": "the body is a plain box" if block else "the body is not a plain box",
        },
        {
            "name": "base_size",
            "label": "Base size",
            "value": float(f"{size:.2g}"),
            "unit": "m",
            "why": f"{why}; a first mesh, not a checked one",
        },
    ]


def _monitors(setup: Setup, saved: JSON) -> list[JSON]:
    if saved:
        kept = saved.get("monitors")
        return [m for m in kept if isinstance(m, dict)] if isinstance(kept, list) else []
    return [
        {
            "name": m.name,
            "kind": m.kind,
            "operation": m.operation,
            **({} if m.operation == "flow_rate" else {"field": m.field}),
            "on": [m.on] if m.on else [],
            "include": True,
            "why": m.why,
        }
        for m in setup.monitors
    ]
