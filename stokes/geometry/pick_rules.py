"""Faces and edges picked by a rule instead of by number (ADR-0065).

**Why.** A feature that names "edge 7" is right until the model changes: a wider plate or one more
hole renumbers the edges, and a fillet lands somewhere else. "The circles on the top" stays true. An
assistant can also write the rule without first building the body and listing its edges, so a whole
part is one recipe.

A rule is an object of tests that must all hold; a list of rules picks what any of them picks.

Faces:
    ``at``: x_min, x_max, y_min, y_max, z_min or z_max, a flat face at that end of the body;
    ``normal`` [x, y, z] with ``angle_deg`` (5): flat faces that face that way;
    ``surface``: plane, cylinder, cone, sphere, torus or other; ``radius`` of a round one;
    ``area_min``, ``area_max``; ``box`` {min, max} on the centre;
    ``largest`` or ``smallest`` n; ``near`` [x, y, z] with ``count`` (1); ``all`` true.
Edges:
    ``at``: the whole edge lies at that end; ``curve``: line, circle, ellipse, spline or other;
    ``along`` [x, y, z] with ``angle_deg`` (5): straight edges parallel to it; ``radius``;
    ``length_min``, ``length_max``; ``box``; ``longest`` or ``shortest`` n; ``near``; ``all``;
    ``on``: a face rule, edges that bound a face it picks;
    ``between``: two face rules, edges where a face of one meets a face of the other.

Lengths are metres or text with a unit ("5 [mm]"); a written rule keeps numbers only. Import rule:
standard library and ``stokes.units``; the worker and the server both read it.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from stokes.errors import ValidationError

Vec = tuple[float, float, float]
ENDS = ("x_min", "x_max", "y_min", "y_max", "z_min", "z_max")
SURFACES = ("plane", "cylinder", "cone", "sphere", "torus", "other")
CURVES = ("line", "circle", "ellipse", "spline", "other")
_COMMON = frozenset({"at", "angle_deg", "radius", "box", "near", "count", "all"})
FACE_TESTS = _COMMON | {"normal", "surface", "area_min", "area_max", "largest", "smallest"}
EDGE_TESTS = _COMMON | {
    "along",
    "curve",
    "length_min",
    "length_max",
    "longest",
    "shortest",
    "on",
    "between",
}
MAX_RULES = 32
CLOSE = 1e-4
"""How near an end counts as at it, as a share of the body's diagonal."""
RADIUS_SHARE = 1e-3
"""How near two radii are the same, as a share of the one asked for."""

Rule = dict[str, Any]  # Any: JSON


@dataclass(frozen=True)
class FaceFacts:
    """What a rule can ask of a face, in metres."""

    id: int
    surface: str
    centre: Vec
    normal: Vec | None
    """The outward unit normal of a flat face; None for a curved one."""
    area: float
    radius: float | None
    low: Vec
    high: Vec


@dataclass(frozen=True)
class EdgeFacts:
    """What a rule can ask of an edge, in metres."""

    id: int
    curve: str
    centre: Vec
    direction: Vec
    length: float
    radius: float | None
    low: Vec
    high: Vec
    faces: tuple[int, ...]


# ------------------------------------------------------------------ writing a rule
def validate_rule(value: Any, kind: str) -> list[Rule]:  # Any: JSON
    """The rule as it is stored: a list of objects with plain numbers. ``kind`` is ``faces``,
    ``edges``, or ``either`` for a tool that takes both. A test that does not exist is refused with
    the ones that do."""
    if value is None or value in ({}, []):
        return []
    rules = value if isinstance(value, list) else [value]
    if len(rules) > MAX_RULES:
        raise _bad(f"at most {MAX_RULES} rules")
    return [_one(rule, kind) for rule in rules]


def _one(rule: Any, kind: str) -> Rule:  # Any: JSON
    known = {"faces": FACE_TESTS, "edges": EDGE_TESTS}.get(kind, FACE_TESTS | EDGE_TESTS)
    if not isinstance(rule, dict) or not rule:
        raise _bad(f"a rule is an object of tests: {', '.join(sorted(known))}")
    unknown = sorted(set(rule) - known)
    if unknown:
        raise _bad(f"unknown test {unknown[0]!r} for {kind}; it can use {', '.join(sorted(known))}")
    if not set(rule) - {"count", "angle_deg"}:
        raise _bad("a rule needs a test beside count and angle_deg")
    return {name: _value(name, value) for name, value in rule.items()}


def _value(name: str, value: Any) -> Any:  # Any: JSON
    """One test's value, checked and in SI: a length unless the test is listed."""
    reader = _READERS.get(name)
    if reader is not None:
        return reader(name, value)
    return _quantity(value, "area" if name.startswith("area") else "length", name)


def _word(name: str, value: Any) -> str:  # Any: JSON
    known = {"at": ENDS, "surface": SURFACES, "curve": CURVES}[name]
    if value not in known:
        raise _bad(f"{name} must be one of {', '.join(known)}; got {value!r}")
    return str(value)


def _box(name: str, value: Any) -> dict[str, list[float]]:  # Any: JSON
    if not isinstance(value, dict) or set(value) != {"min", "max"}:
        raise _bad(f"{name} needs min and max")
    return {end: _three("near", corner) for end, corner in value.items()}


def _how_many(name: str, value: Any) -> int:  # Any: JSON
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise _bad(f"{name} is how many: a whole number of 1 or more")
    return value


def _true(name: str, value: Any) -> bool:  # Any: JSON
    return value is True or _refuse(f"{name} is true, or left out")


def _three(name: str, value: Any) -> list[float]:  # Any: JSON
    if not isinstance(value, list | tuple) or len(value) != 3:
        raise _bad(f"{name} needs three numbers")
    if name == "near":
        return [_quantity(v, "length", name) for v in value]
    found = [_number(v, name) for v in value]
    if not any(found):
        raise _bad(f"{name} must not be zero")
    return found


def _nested(name: str, value: Any) -> Any:  # Any: JSON
    """The face rules inside an edge rule."""
    if name == "on":
        return validate_rule(value, "faces") or _refuse("on needs a face rule")
    if not isinstance(value, list) or len(value) != 2:
        raise _bad("between needs two face rules")
    return [validate_rule(v, "faces") or _refuse("between needs two face rules") for v in value]


def _bad(message: str) -> ValidationError:
    return ValidationError(f"the pick rule: {message}", details={"parameter": "where"})


def _refuse(message: str) -> Any:  # Any: never returns
    raise _bad(message)


def _plain(name: str, value: Any) -> float:  # Any: JSON
    return _number(value, name)


def _number(value: Any, name: str) -> float:  # Any: JSON
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise _bad(f"{name} needs a number")
    return float(value)


def _quantity(value: Any, what: str, name: str) -> float:  # Any: JSON
    from stokes.units import dimension, parse_quantity, to_si

    if isinstance(value, str):
        dim = dimension(what)
        return float(to_si(parse_quantity(value, dim), dim))
    return _number(value, name)


_READERS: dict[str, Callable[[str, Any], Any]] = {  # Any: JSON
    **dict.fromkeys(("at", "surface", "curve"), _word),
    **dict.fromkeys(("normal", "along", "near"), _three),
    **dict.fromkeys(("largest", "smallest", "longest", "shortest", "count"), _how_many),
    **dict.fromkeys(("on", "between"), _nested),
    "box": _box,
    "all": _true,
    "angle_deg": _plain,
}


# ------------------------------------------------------------------ applying one
def pick_faces(rules: Sequence[Rule], faces: Sequence[FaceFacts]) -> list[int]:
    """The ids of the faces any rule picks, in id order."""
    low, high = _extent(faces)
    return sorted({i for rule in rules for i in _faces(rule, faces, low, high)})


def pick_edges(
    rules: Sequence[Rule], edges: Sequence[EdgeFacts], faces: Sequence[FaceFacts]
) -> list[int]:
    """The ids of the edges any rule picks, in id order."""
    low, high = _extent(faces)
    return sorted({i for rule in rules for i in _edges(rule, edges, faces, low, high)})


def _extent(faces: Sequence[FaceFacts]) -> tuple[Vec, Vec]:
    if not faces:
        return (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)
    return (
        _vec(min(f.low[k] for f in faces) for k in range(3)),
        _vec(max(f.high[k] for f in faces) for k in range(3)),
    )


def _vec(values: Any) -> Vec:  # Any: three floats
    a, b, c = values
    return a, b, c


def _at(end: str, item: FaceFacts | EdgeFacts, low: Vec, high: Vec) -> bool:
    """The whole face or edge lies at that end of the body."""
    axis = "xyz".index(end[0])
    level = low[axis] if end.endswith("min") else high[axis]
    near = CLOSE * math.dist(low, high)
    return abs(item.low[axis] - level) <= near and abs(item.high[axis] - level) <= near


def _common(rule: Rule, item: FaceFacts | EdgeFacts, low: Vec, high: Vec) -> bool:
    if "at" in rule and not _at(rule["at"], item, low, high):
        return False
    if "radius" in rule and (
        item.radius is None or abs(item.radius - rule["radius"]) > RADIUS_SHARE * rule["radius"]
    ):
        return False
    if "box" in rule:
        ends = zip(rule["box"]["min"], item.centre, rule["box"]["max"], strict=True)
        return all(a <= c <= b for a, c, b in ends)
    return True


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    size = math.hypot(*a) * math.hypot(*b)
    return sum(x * y for x, y in zip(a, b, strict=True)) / size if size else 0.0


def _within(rule: Rule) -> float:
    return math.cos(math.radians(rule.get("angle_deg", 5.0)))


def _faces(rule: Rule, faces: Sequence[FaceFacts], low: Vec, high: Vec) -> list[int]:
    found = [
        f
        for f in faces
        if _common(rule, f, low, high)
        and ("surface" not in rule or f.surface == rule["surface"])
        and ("normal" not in rule or _faces_way(rule, f))
        and rule.get("area_min", 0.0) <= f.area <= rule.get("area_max", math.inf)
    ]
    return [f.id for f in _best(rule, found, lambda f: f.area, ("largest", "smallest"))]


def _faces_way(rule: Rule, face: FaceFacts) -> bool:
    return face.normal is not None and _cosine(face.normal, rule["normal"]) >= _within(rule)


def _edges(
    rule: Rule, edges: Sequence[EdgeFacts], faces: Sequence[FaceFacts], low: Vec, high: Vec
) -> list[int]:
    on = set(pick_faces(rule["on"], faces)) if "on" in rule else None
    pair = [set(pick_faces(r, faces)) for r in rule["between"]] if "between" in rule else None

    def holds(e: EdgeFacts) -> bool:
        if not _common(rule, e, low, high) or rule.get("curve", e.curve) != e.curve:
            return False
        if "along" in rule and (
            e.curve != "line" or abs(_cosine(e.direction, rule["along"])) < _within(rule)
        ):
            return False
        if not rule.get("length_min", 0.0) <= e.length <= rule.get("length_max", math.inf):
            return False
        if on is not None and not on.intersection(e.faces):
            return False
        return pair is None or any(
            a in pair[0] and b in pair[1] for a in e.faces for b in e.faces if a != b
        )

    found = [e for e in edges if holds(e)]
    return [e.id for e in _best(rule, found, lambda e: e.length, ("longest", "shortest"))]


def _best[T: (FaceFacts, EdgeFacts)](
    rule: Rule, found: list[T], size: Callable[[T], float], words: tuple[str, str]
) -> list[T]:
    """The n largest or smallest, or the nearest to a point, of what passed the tests. Equal ones
    keep their order, so the same body always gives the same pick."""
    most, least = words
    if most in rule:
        found = sorted(found, key=lambda i: -size(i))[: rule[most]]
    if least in rule:
        found = sorted(found, key=size)[: rule[least]]
    if "near" in rule:
        found = sorted(found, key=lambda i: math.dist(i.centre, rule["near"]))
        found = found[: rule.get("count", 1)]
    return found


# ------------------------------------------------------------------ saying one
def describe(rules: Sequence[Rule], kind: str) -> str:
    """The rule in words, for an error: ``edges with curve circle, at z_max``."""
    said = [
        ", ".join(f"{name} {value}" for name, value in rule.items() if value is not True) or "all"
        for rule in rules
    ]
    return f"{kind} with {' or '.join(said)}"
