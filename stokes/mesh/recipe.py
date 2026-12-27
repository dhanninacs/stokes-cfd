"""A mesh set-up in one piece: saved, handed to an agent, or used on another model (ADR-0070).

A recipe is JSON: the settings that differ from their defaults, what each boundary asks of the mesh,
the refinements, and the changes to the finished mesh in their order. Boundaries and bodies are kept
by name, so it fits any model with the same names; what it cannot find there is left out and said.
Not in it: the computer it ran on, the part, and sizes taken from a run.

Saved ones are the user's files, ``$STOKES_HOME/mesh_recipes/<name>.json``, read as untrusted text.
Headless: the commands and the model.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

from stokes.mesh.errors import MeshInvalid
from stokes.model.nodes import QuantityValue

if TYPE_CHECKING:
    from stokes.api.session import Session
    from stokes.model.nodes import Node
    from stokes.model.project import Project

JSON = dict[str, Any]  # Any: JSON
NOT_KEPT = frozenset({"mesher", "host", "cores", "domain_part"})
"""Settings of a computer or of one part, and the mesher, which has its own place."""
BY_NAME = ("tag", "into", "other_tag", "body", "marked")
"""What names another node: a boundary, a body, or the change that marked some faces."""
ON_BOUNDARY = (
    "layers",
    "layer_first_height",
    "layer_total_thickness",
    "layer_growth",
    "thin_places",
    "sharp_edges",
    "align_cells",
    "auto_sizes",
    "mesh_size",
)


def recipe_of(project: Project) -> JSON:
    """The open project's mesh set-up."""
    from stokes.mesh.edits import edit_nodes
    from stokes.mesh.refinements import refinement_nodes
    from stokes.model import registry

    settings = project.find("/mesh/settings")
    boundaries = {}
    for node in project.nodes():
        if node.type != "boundary":
            continue
        own = {name: _asked(node, name) for name in ON_BOUNDARY}
        defaults = {p.name: p.default for p in registry.get("boundary").params}
        own = {k: v for k, v in own.items() if v != defaults[k]}
        if own:
            boundaries[node.name] = own
    return {
        "version": 1,
        "mesher": "snappy" if settings is None else str(settings.params["mesher"]),
        "settings": {} if settings is None else _changed(settings),
        "boundaries": boundaries,
        "refinements": [
            {"name": n.name, **_named(project, n, {})}
            for n in refinement_nodes(project)
            if n.params.get("shape") != "solution"
        ],
        "edits": [{"name": n.name, **_named(project, n, {})} for n in edit_nodes(project)],
    }


def _asked(boundary: Node, name: str) -> Any:  # Any: JSON
    """What a boundary asks of the mesh. A length or a growth of zero is one left empty; zero layers
    are none, which is an answer."""
    value = _plain(boundary.params.get(name))
    return None if name != "layers" and value == 0 else value


def _plain(value: Any) -> Any:  # Any: a stored parameter, JSON
    if isinstance(value, QuantityValue):
        return value.expr or value.value
    return list(value) if isinstance(value, tuple) else value


def _changed(settings: Node) -> JSON:
    from stokes.model import registry

    out = {}
    for spec in registry.get(settings.type).params:
        if spec.kind == "vector":  # stored as its three components
            value = [_plain(settings.params.get(f"{spec.name}.{axis}")) for axis in "xyz"]
            value = [0.0 if part is None else part for part in value]
            if value == list(spec.default):
                continue
        else:
            value = _plain(settings.params.get(spec.name))
        if spec.name not in NOT_KEPT and value is not None and value != _plain(spec.default):
            out[spec.name] = value
    return out


def _named(project: Project, node: Node, out: JSON) -> JSON:
    """A node's parameters as its command takes them: vectors whole, tags and bodies by name."""
    from stokes.api.commands.mesh_refine import USED as SHAPE_USES
    from stokes.mesh.edits import USED as EDIT_USES

    key = "kind" if node.type == "mesh_edit" else "shape"
    chosen = str(node.params.get(key))
    out[key] = chosen
    for name in (EDIT_USES if key == "kind" else SHAPE_USES).get(chosen, ()):
        if f"{name}.x" in node.params:
            out[name] = [_plain(node.params[f"{name}.{axis}"]) for axis in "xyz"]
            continue
        value = _plain(node.params.get(name))
        if name in BY_NAME and value:
            found = project.find(str(value))
            value = None if found is None else found.name
        if value not in (None, ""):
            out[name] = value
    return out


# ---------------------------------------------------------------- the files


def folder() -> Path:
    from stokes.workspace.merge import stokes_home

    return stokes_home() / "mesh_recipes"


def path_of(name: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_]{1,64}", name):
        raise MeshInvalid(
            f"{name[:80]!r} cannot name a mesh recipe: use letters, digits and underscores"
        )
    return folder() / f"{name}.json"


def saved() -> list[str]:
    return sorted(p.stem for p in folder().glob("*.json")) if folder().is_dir() else []


def save(name: str, recipe: JSON, overwrite: bool) -> None:
    from stokes.workspace.files import write_file

    path = path_of(name)
    if path.exists() and not overwrite:
        raise MeshInvalid(f"there is already a mesh recipe {name!r}; choose another, or overwrite")
    write_file(path, recipe)


def read(name: str) -> JSON:
    from stokes.workspace.files import read_file

    path = path_of(name)
    found = read_file(path, "mesh recipe", within=folder())
    if not path.is_file() or not found.readable:
        raise MeshInvalid(
            f"you have no mesh recipe {name!r}", details={"code": "mesh.invalid", "saved": saved()}
        )
    return dict(found.document)


# ---------------------------------------------------------------- using one


def checked(recipe: Any) -> JSON:  # Any: JSON from a client or a file
    """A recipe whose parts have the shapes they are read with, or a refusal saying which has not.
    The values are checked by the commands that set them."""
    shapes: dict[str, type] = {
        "mesher": str,
        "settings": dict,
        "boundaries": dict,
        "refinements": list,
        "edits": list,
    }
    if not isinstance(recipe, dict):
        raise MeshInvalid("a mesh recipe is an object, as mesh.recipe returns it")
    out: JSON = {}
    for name, kind in shapes.items():
        value = recipe.get(name, "snappy" if kind is str else kind())
        rows = value.values() if isinstance(value, dict) and name == "boundaries" else value
        if not isinstance(value, kind) or (
            name in ("boundaries", "refinements", "edits")
            and not all(isinstance(row, dict) for row in rows)
        ):
            raise MeshInvalid(f"the recipe's {name!r} is not what mesh.recipe writes there")
        out[name] = value
    if unknown := set(recipe) - set(shapes) - {"version"}:
        raise MeshInvalid(f"a mesh recipe has no {', '.join(sorted(map(str, unknown)))}")
    return out


def use(session: Session, recipe: JSON, seed: str) -> list[str]:
    """Make the open project's mesh set-up the recipe's; what was left out, one line each."""
    from stokes.mesh.edits import edit_nodes
    from stokes.mesh.refinements import refinement_nodes
    from stokes.model import registry
    from stokes.model.ids import stable_id

    project = session.require_project()
    left: list[str] = []
    settings = project.find("/mesh/settings")
    back = {} if settings is None else dict.fromkeys(_changed(settings))
    defaults = {p.name: _plain(p.default) for p in registry.get("mesh_settings").params}
    values = {**{name: defaults[name] for name in back}, **recipe["settings"]}
    values = {k: v for k, v in values.items() if k not in NOT_KEPT}
    session.execute("mesh.configure", mesher=recipe["mesher"], values=values)

    held = {n.name: n for n in project.nodes() if n.type == "boundary"}
    plain = {p.name: p.default for p in registry.get("boundary").params}
    for name, node in held.items():
        wanted = recipe["boundaries"].get(name, {})
        for param in ON_BOUNDARY:
            now, then = _asked(node, param), wanted.get(param, plain[param])
            if now != then:
                session.execute("parameter.set", node=node.id, name=param, value=then)
    left += [f"no boundary {name!r}" for name in recipe["boundaries"] if name not in held]

    names = {n.name for n in project.nodes() if n.type in ("tag", "boundary", "part")}
    for what, nodes, key in (
        ("refine", refinement_nodes(project), "refinements"),
        ("edit", edit_nodes(project), "edits"),
    ):
        word = "refinement" if what == "refine" else "edit"
        for node in list(nodes):
            session.execute(f"mesh.{what}_remove", **{word: node.id})
        for number, row in enumerate(recipe[key]):
            gone = [str(row[k]) for k in BY_NAME if row.get(k) and row[k] not in names]
            if gone:
                left.append(f"{row.get('name', what)}: there is no {gone[0]!r}")
                continue
            made = stable_id("n", f"{seed}:{key}:{number}")
            added = session.execute(f"mesh.{what}_add", **{**row, "node_id": made})
            names.add(str(added["name"]))
    return left
