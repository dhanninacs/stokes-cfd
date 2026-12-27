"""A solid model as one document: what ``cad.build`` reads and ``cad.recipe`` writes (ADR-0065).

A recipe is the named parameters and the features in the order they are made::

    {"parameters": {"D": "50 [mm]", "bore": "D / 2"},
     "features": [
       {"name": "disc", "type": "cylinder", "params": {"radius": "D", "depth": "10 [mm]"}},
       {"name": "hub", "type": "extrude", "on": "disc",
        "params": {"combine": "join", "profile": "circle", "radius": "bore", "depth": "30 [mm]"}},
       {"name": "rim", "type": "fillet", "on": "hub",
        "params": {"where": {"at": "z_max", "curve": "circle"}, "size": "2 [mm]"}}]}

The types are the words a person uses; each is an operation of the model with some choices made
(:data:`FEATURES`), so what is built can be changed in the window, by ``parameter.set`` or by a
study like anything else. ``on`` names the feature (or a part of the project) a feature works
on: the last one when it is left out.

Any length or angle may be an expression of the parameters. A sketch's points and a pipe's path are
lists, which the model does not track expressions in, so an expression there becomes a dimension of
that feature (:func:`lift`), which it does track.

This module checks a recipe and turns it into operations; the commands run them. Import rule: the
model and ``stokes.units``; no OCP, no numpy.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from stokes.errors import StokesError, ValidationError
from stokes.geometry.model import OPERATION_COMMON, OPERATIONS_PATH
from stokes.model import QuantityValue
from stokes.model.schema import NAME_RE

if TYPE_CHECKING:
    from stokes.model import Node, Project

MAX_FEATURES = 200
JsonMap = dict[str, Any]  # Any: JSON


@dataclass(frozen=True)
class Feature:
    """One word of the recipe: the operation it is, the choices it makes and what it works on."""

    op: str
    preset: Mapping[str, str | float] = field(default_factory=dict)
    reads: str = "one"
    """none, one body, many bodies, or maybe (a sketch: only to join or cut)."""
    says: str = ""


_SKETCH = "solid_sketch"
FEATURES: dict[str, Feature] = {
    "box": Feature(
        _SKETCH, {"profile": "rectangle", "method": "extrude"}, "maybe", "width, height, depth"
    ),
    "cylinder": Feature(
        _SKETCH, {"profile": "circle", "method": "extrude"}, "maybe", "radius, depth"
    ),
    "prism": Feature(
        _SKETCH, {"profile": "polygon", "method": "extrude"}, "maybe", "radius, sides, depth"
    ),
    "sphere": Feature(
        _SKETCH, {"profile": "circle", "method": "revolve", "axis_distance": 0.0}, "maybe", "radius"
    ),
    "ring": Feature(
        _SKETCH, {"profile": "circle", "method": "revolve"}, "maybe", "radius, axis_distance"
    ),
    "wing": Feature(
        _SKETCH, {"profile": "airfoil", "method": "extrude"}, "maybe", "naca, chord, attack, depth"
    ),
    "extrude": Feature(
        _SKETCH, {"method": "extrude"}, "maybe", "profile or points or entities, depth"
    ),
    "revolve": Feature(
        _SKETCH, {"method": "revolve"}, "maybe", "profile or points or entities, angle"
    ),
    "pipe": Feature("pipe", {}, "none", "path, bend_radius, section, diameter, wall"),
    "coil": Feature("coil", {}, "none", "radius, pitch, turns, diameter, wall"),
    "transition": Feature("transition", {}, "none", "start_section, end_section, length"),
    "patch": Feature(
        _SKETCH,
        {"combine": "imprint"},
        "one",
        "profile and its size, plane, origin: marks an area of a flat face, for tags",
    ),
    "fillet": Feature("edge_blend", {"kind": "fillet"}, "one", "where (edges), size"),
    "chamfer": Feature("edge_blend", {"kind": "chamfer"}, "one", "where (edges), size"),
    "shell": Feature("hollow", {}, "one", "where (open faces), thickness"),
    "thicken": Feature("thicken", {}, "one", "thickness, side: an open sheet made a solid"),
    "push_pull": Feature("push_pull", {}, "one", "where (faces), distance"),
    "hole": Feature("hole", {}, "one", "where (one flat face), diameter, offset, through, depth"),
    "split": Feature("split_solid", {}, "one", "normal, position"),
    "linear_pattern": Feature(
        "pattern_solid", {"kind": "linear"}, "one", "axis, count, pitch, merge"
    ),
    "polar_pattern": Feature(
        "pattern_solid", {"kind": "polar"}, "one", "axis, count, centre, merge"
    ),
    "grid_pattern": Feature(
        "pattern_solid",
        {"kind": "grid"},
        "one",
        "axis, count, pitch, row_axis, rows, row_pitch, staggered, merge",
    ),
    "move": Feature("transform", {"kind": "translate"}, "many", "offset"),
    "rotate": Feature("transform", {"kind": "rotate"}, "many", "axis, centre, angle"),
    "mirror": Feature("transform", {"kind": "mirror"}, "many", "axis, centre"),
    "scale": Feature("transform", {"kind": "scale"}, "many", "factor, centre"),
    "fluid_volume": Feature(
        "flow_volume", {}, "many", "where (its openings; default every hole in a flat face)"
    ),
    "enclosure": Feature("enclosure", {}, "many", "shape, factors or margins, flow, symmetry"),
    "remove_faces": Feature(
        "defeature", {}, "many", "where (the faces of a fillet, a hole, a boss)"
    ),
    "clean_up": Feature(
        "clean_up",
        {},
        "one",
        "sizes up to which each kind of detail goes: holes, pockets, bosses, fillets, chamfers, "
        "narrow_faces, small_faces, short_edges, voids, small_bodies; keep_where (a face rule) "
        "spares some. geometry.details lists what there is",
    ),
    "merge_faces": Feature("unify", {}, "many", "faces on one surface become one"),
    "to_solid": Feature("to_solid", {}, "many", "an implicit body as an exact solid"),
    "to_implicit": Feature("implicit_convert", {}, "one", "a solid as an implicit body"),
    "blend": Feature(
        "implicit_boolean", {"op": "union"}, "many", "with, blend_radius (a rounded union)"
    ),
    "offset": Feature("implicit_offset", {"kind": "offset"}, "one", "distance (implicit result)"),
    "lattice": Feature(
        "implicit_lattice", {}, "one", "kind, form, cell, thickness (implicit result)"
    ),
    "union": Feature("boolean", {"op": "fuse"}, "many", "with: the bodies to join"),
    "subtract": Feature("boolean", {"op": "cut"}, "many", "with: the bodies that cut"),
    "intersect": Feature("boolean", {"op": "common"}, "many", "with: the other bodies"),
}
"""Every feature type, in the order a person meets them."""
_KEYS = frozenset({"name", "type", "on", "with", "params"})


@dataclass
class Step:
    """One feature, ready to be made: an operation, its parameters and the features it reads."""

    name: str
    type: str
    op: str
    params: JsonMap
    on: list[str]
    tools: list[str]


def feature_help() -> str:
    """The feature types with what each reads, for the command's description."""
    return "; ".join(f"{word} ({feature.says})" for word, feature in FEATURES.items())


# ------------------------------------------------------------------ reading a recipe
def read_features(project: Project, features: Any) -> list[Step]:  # Any: JSON
    """The steps of a recipe, every one checked before anything is made: the names, the types, the
    parameters and what each feature works on. A refusal names the feature and what it can be."""
    if not isinstance(features, list) or not features:
        raise ValidationError("features is a list of at least one feature")
    if len(features) > MAX_FEATURES:
        raise ValidationError(f"at most {MAX_FEATURES} features in one recipe")
    steps: list[Step] = []
    for index, raw in enumerate(features):
        steps.append(_step(project, raw, index, steps))
    return steps


def _step(project: Project, raw: Any, index: int, before: Sequence[Step]) -> Step:  # Any: JSON
    if not isinstance(raw, dict):
        raise ValidationError(f"feature {index + 1} is not an object")
    name = raw.get("name")
    if not isinstance(name, str) or not NAME_RE.match(name):
        raise ValidationError(
            f"feature {index + 1} needs a name of letters, digits and underscores",
            details={"feature": index},
        )
    unknown = sorted(set(raw) - _KEYS)
    if unknown:
        raise _bad(name, f"has no {unknown[0]!r}; it takes {', '.join(sorted(_KEYS))}")
    if any(s.name == name for s in before):
        raise _bad(name, "is named twice")
    feature = FEATURES.get(str(raw.get("type")))
    if feature is None:
        raise _bad(name, f"has type {raw.get('type')!r}; it can be {', '.join(FEATURES)}")
    own = raw.get("params") or {}
    if not isinstance(own, dict):
        raise _bad(name, "has params that are not an object")
    params = _params(project, name, feature, {**feature.preset, **own})
    on = _refs(name, raw.get("on"), "on")
    tools = _refs(name, raw.get("with"), "with")
    joins = params.get("combine") in ("join", "cut", "intersect", "imprint")
    if feature.reads == "none" and on:
        raise _bad(name, f"is a {raw['type']}, which stands alone: leave out `on`")
    if feature.reads == "maybe":
        if on and not joins:
            raise _bad(name, "works on a body: say combine: join or cut in its params")
        needs = joins
    else:
        needs = feature.reads != "none"
    if needs and not on:
        if not before:
            raise _bad(name, "needs `on`: the feature or part it works on")
        on = [before[-1].name]
    if tools and feature.op not in ("boolean", "implicit_boolean"):
        raise _bad(name, "has `with`, which only union, subtract, intersect and blend read")
    if feature.op in ("boolean", "implicit_boolean") and not tools and len(on) < 2:
        raise _bad(name, "needs `with`: the bodies it joins or cuts with")
    return Step(name, str(raw["type"]), feature.op, params, on, tools)


def _params(project: Project, name: str, feature: Feature, given: JsonMap) -> JsonMap:
    specs = {p.name: p for p in project.registry.get(feature.op).params}
    known = [n for n in specs if n not in OPERATION_COMMON and n != "tools"]
    params = dict(given)
    if "points" in params and feature.op == _SKETCH:
        params["entities"] = closed_polygon(name, params.pop("points"))
    if params.get("entities") and feature.op == _SKETCH:
        params["profile"] = "custom"
    unknown = sorted(set(params) - set(known))
    if unknown:
        raise _bad(name, f"has no parameter {unknown[0]!r}; it can have {', '.join(known)}")
    for key in ("entities", "path"):
        if key in params:
            lift(params, key)
    return params


def closed_polygon(name: str, points: Any) -> list[JsonMap]:  # Any: JSON
    """The lines round a list of ``[u, v]`` corners, the last joined to the first."""
    good = isinstance(points, list) and len(points) >= 3
    for p in points if good else ():
        good = good and isinstance(p, list | tuple) and len(p) == 2
    if not good:
        raise _bad(name, "has points that are not three or more [u, v] corners")
    ends = [*points[1:], points[0]]
    return [{"kind": "line", "a": a, "b": b} for a, b in zip(points, ends, strict=True)]


def _refs(name: str, value: Any, key: str) -> list[str]:  # Any: JSON
    items = [] if value is None else [value] if isinstance(value, str) else value
    if not isinstance(items, list) or not all(isinstance(v, str) and v for v in items):
        raise _bad(name, f"has a {key!r} that is not a name or a list of names")
    return list(dict.fromkeys(items))


def _bad(name: str, says: str) -> ValidationError:
    return ValidationError(f"feature {name!r} {says}", details={"feature": name})


def lift(params: JsonMap, key: str) -> None:
    """Move the expressions in ``params[key]`` (a sketch's entities, a pipe's path) into the
    feature's ``dimensions`` and name them there: the model follows a dimension when a parameter
    changes, and does not look inside a list. A text that names the feature's own dimensions
    already, or is only a quantity, stays."""
    from stokes.units.expressions import references

    dims: JsonMap = dict(params.get("dimensions") or {})
    named: dict[str, str] = {}

    def one(value: Any) -> Any:  # Any: JSON
        if isinstance(value, dict):
            return {k: v if k == "kind" else one(v) for k, v in value.items()}
        if isinstance(value, list | tuple):
            return [one(v) for v in value]
        if not isinstance(value, str):
            return value
        try:
            names = set(references(value))
        except StokesError:
            return value  # refused where it is evaluated, with the entity's name
        if not names or names <= set(dims):
            return value
        if value not in named:
            number = len(named) + 1
            while f"d{number}" in dims or f"d{number}" in named.values():
                number += 1
            named[value] = f"d{number}"
        return named[value]

    params[key] = one(params[key])
    if named:
        params["dimensions"] = {**dims, **{name: text for text, name in named.items()}}


# ------------------------------------------------------------------ writing one
def write_recipe(project: Project) -> JsonMap:
    """The model as a recipe: the parameters its features follow, and its features in the order
    they are made, each with the values that are not the default. ``left_out`` names operations
    that are not features (repairs, fluid extraction, implicit bodies), which it does not hold."""
    group = project.find(OPERATIONS_PATH)
    ops = [n for n in group.walk() if n.type != "group"] if group is not None else []
    maker = {str(part): op.name for op in ops for part in op.params.get("outputs") or []}
    kinds = {feature.op for feature in FEATURES.values()}
    features, left_out = [], []
    for op in ops:
        if op.type not in kinds or _word(op) is None:
            left_out.append(op.path)
            continue
        features.append(_write(project, op, maker))
    return {"parameters": _parameters(project), "features": features, "left_out": left_out}


def _write(project: Project, op: Node, maker: Mapping[str, str]) -> JsonMap:
    params: JsonMap = {}
    for spec in project.registry.get(op.type).params:
        if spec.name in OPERATION_COMMON or spec.name == "tools":
            continue
        value = _stored(op, spec.name, spec.kind)
        if value is not None and value not in (_plain(spec.default), [], {}):
            params[spec.name] = value
    word = _word(op) or op.type
    for name, fixed in FEATURES[word].preset.items():
        if params.get(name) == fixed:
            del params[name]

    def refs(key: str) -> list[str]:
        return [_ref(project, str(p), maker) for p in op.params.get(key) or []]

    out: JsonMap = {"name": op.name, "type": word}
    if refs("inputs"):
        out["on"] = refs("inputs")
    if refs("tools"):
        out["with"] = refs("tools")
    return {**out, "params": params}


def _ref(project: Project, part: str, maker: Mapping[str, str]) -> str:
    if part in maker:
        return maker[part]
    node = project.find(part)
    return node.path if node is not None else part


def _word(op: Node) -> str | None:
    """The type a feature is written with: the first whose choices this operation has, or None (an
    implicit difference has no word of its own)."""
    fits = [
        word
        for word, feature in FEATURES.items()
        if feature.op == op.type
        and all(_plain(op.params.get(k)) == v for k, v in feature.preset.items())
    ]
    return fits[0] if fits else None


def _stored(op: Node, name: str, kind: str) -> Any:  # Any: JSON
    """A parameter as a recipe writes it: a quantity as its expression, or in SI."""
    if kind == "vector":
        parts = [_plain(op.params.get(f"{name}.{axis}")) for axis in "xyz"]
        return parts if any(parts) else None
    if kind == "quantity_map":
        prefix = f"{name}."
        return {k[len(prefix) :]: _plain(v) for k, v in op.params.items() if k.startswith(prefix)}
    return _plain(op.params.get(name))


def _plain(value: Any) -> Any:  # Any: a stored parameter, JSON
    if isinstance(value, QuantityValue):
        return value.expr or value.value
    return list(value) if isinstance(value, tuple) else value


def _parameters(project: Project) -> JsonMap:
    from stokes.model.project import PARAMETERS_PATH

    group = project.find(PARAMETERS_PATH)
    found: JsonMap = {}
    for node in group.children if group is not None else ():
        value = node.params.get("value")
        if node.type == "parameter" and isinstance(value, QuantityValue):
            unit = f" [{value.unit}]" if value.unit else ""
            found[node.name] = value.expr or f"{value.value!r}{unit}"
    return found
