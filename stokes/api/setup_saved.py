"""The user's own set-up templates: a project's set-up without its geometry (ADR-0022 addendum).

A saved template holds the solver settings, the boundaries with their values and where they were on
the body (relative to the spread of its faces), the cell size as a share of the body's smallest
extent, and the surface and volume monitors. Not the geometry, the materials or any result. It is a
file of the user's, ``$STOKES_HOME/templates/<name>.json``, read as untrusted text: what cannot be
read is left out, and every value goes through the commands when the template is applied.

``stokes.api.setup_templates`` makes a plan from one, as it does from the built-in ones.

Headless: the commands, the model and the parts' display meshes.
"""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

from stokes.errors import StokesError
from stokes.geometry import placement
from stokes.physics.conditions.templates import Place, Setting, Setup

if TYPE_CHECKING:
    from stokes.api.session import Session
    from stokes.model.nodes import Node
    from stokes.model.project import Project

JSON = dict[str, Any]  # Any: JSON
PREFIX = "user:"
_NOT_SAVED = frozenset({"host", "cores"})
"""Settings that belong to a computer, not to a case."""
_MODELS = ("engine", "turbulence", "energy", "density_model")
REACH = 0.25
"""How far, as a share of the body, a saved boundary's face may have moved and still be it."""


class TemplateError(StokesError):
    """A template that cannot be read, or a plan that cannot be applied as it is."""

    code = "template.invalid"


# ---------------------------------------------------------------- the files


def folder() -> Path:
    from stokes.workspace.merge import stokes_home

    return stokes_home() / "templates"


def path_of(name: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_]{1,64}", name):
        raise TemplateError(
            f"{name[:80]!r} cannot name a template: use letters, digits and underscores",
            code="template.name_invalid",
        )
    return folder() / f"{name}.json"


def read(name: str) -> JSON:
    """A saved template's document, refused when there is none or it is not one."""
    from stokes.workspace.files import read_file

    path = path_of(name)
    found = read_file(path, "template", within=folder())
    if not path.is_file() or not found.readable:
        raise TemplateError(f"you have no template {name!r}", code="template.not_found")
    return dict(found.document)


def entries() -> list[JSON]:
    """Every saved template, as `template.list` shows it; a file that cannot be read is left out
    (the reader logs it)."""
    out = []
    for path in sorted(folder().glob("*.json")) if folder().is_dir() else []:
        try:
            saved = read(path.stem)
        except StokesError:
            continue
        out.append(
            {
                "id": PREFIX + path.stem,
                "label": str(saved.get("label") or path.stem),
                "summary": str(saved.get("summary") or ""),
                "own": True,
                "solid": bool(saved.get("solid")),
            }
        )
    return out


def save(session: Session, name: str, label: str, summary: str, overwrite: bool) -> str:
    """Save the open project's set-up; the template's id."""
    from stokes.workspace.files import write_file

    path = path_of(name)
    if path.exists() and not overwrite:
        raise TemplateError(
            f"you already have a template {name!r}; choose another name, or overwrite it",
            code="template.name_taken",
        )
    write_file(path, {"version": 1, "label": label or name, "summary": summary, **_kept(session)})
    return PREFIX + name


def remove(ident: str) -> None:
    from stokes.workspace.files import remove_file

    if not ident.startswith(PREFIX):
        raise TemplateError("only a template of your own can be removed")
    if not remove_file(path_of(ident[len(PREFIX) :])):
        raise TemplateError(f"you have no template {ident!r}", code="template.not_found")


# ---------------------------------------------------------------- what is kept


def _kept(session: Session) -> JSON:
    from stokes.api.setup_templates import body_of, default_fluid

    project = session.require_project()
    settings = project.find("/solver/settings")
    if settings is None:
        raise TemplateError("this project has no solver settings to save")
    fluid = body_of(session, default_fluid(project))
    places, where = _places(session, None if fluid is None else fluid["id"])
    mesh = project.find("/mesh/settings")
    size = float(mesh.params["base_size"].value) if mesh is not None else 0.0
    smallest = min(fluid["shape"].size) if fluid is not None else 0.0
    return {
        "settings": _settings(project, settings),
        "places": places,
        "where": where,
        "mesh": {"share": size / smallest} if smallest > 0 and size > 0 else {},
        "monitors": _monitors(project),
        "solid": any(p["body"] == "solid" for p in places),
    }


def _settings(project: Project, node: Node) -> JSON:
    """The models, and every other setting the user has changed from its default: the plan is read
    by a person. Gravity and the operating pressure only count with energy on."""
    from stokes.api.commands.solve import THERMAL_ONLY

    out: JSON = {}
    for spec in project.spec_of(node).params:
        value = _plain(node.params.get(spec.name))
        if value is None or spec.name in _NOT_SAVED:
            continue
        if spec.name in THERMAL_ONLY and not node.params.get("energy"):
            continue
        if spec.name in _MODELS or value != spec.default:
            out[spec.name] = value
    return out


def _places(session: Session, fluid: str | None) -> tuple[list[JSON], JSON]:
    """The boundaries with their values, and where the faces of each are on its body."""
    from stokes.api.commands.setup_plan import boundary_nodes, stored_members
    from stokes.api.setup_templates import body_of

    project = session.require_project()
    shapes: dict[str, JSON | None] = {}
    places: list[JSON] = []
    where: JSON = {}
    for node in boundary_nodes(project):
        tag = project.find(str(node.params.get("tag") or ""))
        if node.type != "boundary" or tag is None:
            continue
        spots: list[JSON] = []
        part = ""
        for member in stored_members(tag):
            part = member.part
            if part not in shapes:
                shapes[part] = body_of(session, project.find(part))
            body = shapes[part]
            if body is None or member.faces is None:
                continue
            ids = {int(i) for i in member.ids(None)}
            spots += [
                {"at": list(_relative(body["shape"], f.centroid)), "normal": list(f.normal)}
                for f in body["shape"].faces
                if f.id in ids
            ]
        if spots:
            kind = str(node.params.get("kind"))
            side = "fluid" if fluid is None or part == fluid else "solid"
            places.append({"name": node.name, "kind": kind, "body": side, "values": _values(node)})
            where[node.name] = spots
    return places, where


def _plain(value: Any) -> Any:  # Any: a stored parameter, JSON out
    """A parameter as a command takes it: a quantity's value (SI), not its expression, which may
    name parameters the next project does not have."""
    return getattr(value, "value", value)


def _values(node: Node) -> JSON:
    """The values the boundary's kind uses; a partner is a node of this project and is not kept."""
    from stokes.physics.conditions.catalogue import BY_ID

    kind = BY_ID[str(node.params.get("kind"))]
    return {
        use.name: _plain(node.params[use.name])
        for use in kind.uses(node.params)
        if node.params.get(use.name) is not None and use.name != "partner"
    }


def _monitors(project: Project) -> list[JSON]:
    """The surface and volume monitors: a point and a force's reference belong to one shape."""
    from stokes.run.monitor_specs import monitor_nodes

    out = []
    for node in monitor_nodes(project):
        params = node.params
        if params.get("kind") not in ("surface", "volume") or params.get("against"):
            continue
        on = [project.find(str(ref)) for ref in params.get("boundaries") or []]
        entry: JSON = {
            "name": node.name,
            "kind": str(params["kind"]),
            "operation": str(params.get("operation")),
            "on": [b.name for b in on if b is not None],
            "include": True,
            "why": "from your template",
        }
        if entry["operation"] != "flow_rate":
            entry["field"] = str(params.get("field"))
        out.append(entry)
    return out


# ---------------------------------------------------------------- read back as a set-up


def parsed(ident: str, saved: JSON) -> Setup:
    """A saved template in the built-in ones' form, what cannot be read left out."""
    from stokes.model import registry

    known = {p.name for p in registry.get("solver_settings").params}
    settings, places = saved.get("settings"), saved.get("places")
    return Setup(
        ident,
        str(saved.get("label") or ident),
        str(saved.get("summary") or ""),
        tuple(
            Setting(str(name), value, "from your template")
            for name, value in (settings.items() if isinstance(settings, dict) else ())
            if name in known
        ),
        tuple(
            Place(
                str(p.get("name")),
                str(p.get("kind")),
                "saved",
                tuple((str(k), v) for k, v in (p.get("values") or {}).items()),
                "solid" if p.get("body") == "solid" else "fluid",
            )
            for p in (places if isinstance(places, list) else ())
            if isinstance(p, dict) and isinstance(p.get("values") or {}, dict)
        ),
        (),
        "liquid",
        across="body",
        solid=bool(saved.get("solid")),
    )


def find_like(shape: placement.Body, spots: Any) -> placement.Found:  # Any: untrusted JSON
    """The faces of this body that are where a saved boundary's were, relative to the body."""
    found: list[placement.Face] = []
    for spot in spots if isinstance(spots, list) else []:
        at, way = _vector(spot, "at"), _vector(spot, "normal")
        if at is None or way is None:
            continue
        near = [
            (math.dist(_relative(shape, f.centroid), at), f.id, f)
            for f in shape.faces
            if sum(a * b for a, b in zip(f.normal, way, strict=True)) > 0.9 and f not in found
        ]
        if near and min(near)[0] <= REACH:
            found.append(min(near)[2])
    if not found:
        return placement.Found((), "this body has no face where it was: pick the faces")
    where = placement.describe(found[0])
    return placement.Found(tuple(found), f"{where} (where it was in your template)")


def _vector(spot: Any, name: str) -> placement.Vector | None:  # Any: untrusted JSON
    raw = spot.get(name) if isinstance(spot, dict) else None
    if not isinstance(raw, list) or len(raw) != 3:
        return None
    if not all(isinstance(v, int | float) and math.isfinite(v) for v in raw):
        return None
    return (float(raw[0]), float(raw[1]), float(raw[2]))


def _relative(shape: placement.Body, point: placement.Vector) -> placement.Vector:
    """A point as a share of the spread of the body's face centres, axis by axis."""
    out = []
    for axis in range(3):
        reach = [f.centroid[axis] for f in shape.faces]
        low, high = min(reach), max(reach)
        out.append((point[axis] - low) / (high - low) if high > low else 0.5)
    return (out[0], out[1], out[2])
