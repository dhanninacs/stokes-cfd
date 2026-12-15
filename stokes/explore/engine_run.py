"""The ``run`` engine's pure half (ADR-0016 addendum): what a solved design point measures, when a
finished point still holds, and which points can share a mesh.

With this engine a point is the project with its inputs set, meshed and solved. Its responses may
name what the run measures, after ``run``: ``run.pressure_drop``, ``run.outlet_temperature``,
``run.monitors.<name>``, ``run.force.x``. A :class:`Measure` is one such name with its dimension,
known from the set-up before anything has run, so a response can be defined and unit-checked first.
:class:`RunResolver` answers those names in an expression and everything else as the ``function``
engine does, so ``run.pressure_drop * run.flow`` is a response too.

**A finished point holds while its key does** (:func:`point_key`): a hash of everything in the
model that decides the answer and of the point's inputs. The varied quantities' own values are left
out, because a point replaces them, and so is what only concerns the display or another study.

Meshing and solving are ``stokes.api.design_runs``, which needs sessions; nothing here does.

Import rule: the standard library, ``stokes.model``, ``stokes.units`` and the study layer.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from stokes.errors import ExpressionError
from stokes.explore.definition import StudyDefinition, VariableDef, si_quantity
from stokes.explore.engine_geometry import MeasuringResolver, base_resolver
from stokes.explore.evaluate import PointRequest
from stokes.model.project import Project
from stokes.units.dimensions import dimension
from stokes.units.registry import Quantity

ENGINE = "run"
PREFIX = "run."

UNIT_DIMENSIONS: Mapping[str, str] = {
    "": "dimensionless",
    "Pa": "pressure",
    "K": "temperature",
    "m/s": "velocity",
    "m2": "area",
    "m2/s": "kinematic_viscosity",
    "m2/s2": "specific_energy",
    "1/s": "frequency",
    "m3/s": "volume_flow",
    "kg/s": "mass_flow",
    "N": "force",
    "N m": "energy",
    "W": "power",
}
"""The unit a run's record writes -> the dimension of a response in it. Every one is the SI unit of
its dimension (N m is a moment, dimensionally an energy), so no value is converted. A unit that is
not here has no dimension to unit-check against, and its quantity is not offered."""


@dataclass(frozen=True)
class Measure:
    """One number a run of this case gives: its name after ``run.``, what to call it, its
    dimension."""

    key: str
    label: str
    dimension: str

    @property
    def expression(self) -> str:
        return PREFIX + self.key

    def to_json(self) -> dict[str, Any]:  # Any: JSON
        dim = dimension(self.dimension)
        return {
            "expression": self.expression,
            "label": self.label,
            "dimension": self.dimension,
            "unit": dim.si_unit,
        }


def measures_in(expression: str) -> bool:
    """Whether an expression names something only a run measures."""
    from stokes.units.expressions import references

    return any(ref.startswith(PREFIX) for ref in references(expression))


class RunResolver(MeasuringResolver):
    """Expression names for a solved point: ``run.*`` from ``values`` (SI, by measure key), the
    rest from the point's project. Without ``values`` every known measure answers one unit of its
    dimension: enough to check an expression before any run."""

    def __init__(
        self,
        project: Project,
        measures: Iterable[Measure],
        values: Mapping[str, float] | None = None,
    ) -> None:
        super().__init__(project, base_resolver(project)._cache)
        self._measures = {m.key: m for m in measures}
        self._values = values

    def __call__(self, ref: str) -> Quantity:
        if not ref.startswith(PREFIX):
            return super().__call__(ref)
        key = ref[len(PREFIX) :]
        measure = self._measures.get(key)
        if measure is None:
            raise ExpressionError(
                f"this case measures no {key!r}; it measures "
                f"{', '.join(self._measures) or 'nothing yet: give it an inlet and an outlet'}",
                details={"ref": ref, "known": [m.expression for m in self._measures.values()]},
            )
        if self._values is None:
            return si_quantity(1.0, dimension(measure.dimension))
        value = self._values.get(key)
        if value is None:
            raise ExpressionError(f"the run did not give the {measure.label}", details={"ref": ref})
        return si_quantity(value, dimension(measure.dimension))


# ---------------------------------------------------------------- when a finished point still holds

_IGNORED_GROUPS = frozenset(
    {"studies", "views", "scenes", "runs", "reference_data", "field_functions"}
)
"""Top-level groups that do not change what a run answers."""
_IGNORED_TYPES = frozenset({"mesh_result"})
_IGNORED_PARAMS = frozenset({"color", "visible", "opacity", "host", "cores", "description"})
"""How it looks, and where and on how many cores it runs: not what it answers."""


def base_key(project: Mapping[str, Any], variables: Sequence[VariableDef]) -> str:  # Any: JSON
    """The hash of what in the base case decides an answer, the varied quantities left out."""
    varied = {(v.target_id, v.target_param) for v in variables}
    text = json.dumps(_kept(project["root"], varied, 0), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _kept(node: Mapping[str, Any], varied: set[tuple[str, str]], depth: int) -> Any:  # Any: JSON
    params: dict[str, Any] = {}  # Any: JSON
    for name, value in (node.get("params") or {}).items():
        if name in _IGNORED_PARAMS:
            continue
        if (str(node.get("id")), name) in varied:
            params[name] = "varied"
        elif isinstance(value, dict) and value.get("expr"):
            # What an expression evaluates to follows from the rest, the varied quantities included.
            params[name] = {"expr": value["expr"]}
        else:
            params[name] = value
    children = [
        _kept(child, varied, depth + 1)
        for child in node.get("children") or []
        if child.get("type") not in _IGNORED_TYPES
        and not (depth == 0 and child.get("name") in _IGNORED_GROUPS)
    ]
    # The project's own name (depth 0) is not part of what it answers.
    return [node.get("id"), "" if depth == 0 else node.get("name"), params, children]


def point_key(base: str, inputs: Mapping[str, float], variables: Sequence[VariableDef]) -> str:
    """The key of one point: the base case's and the point's value of each varied quantity."""
    values = sorted((v.target_id, v.target_param, repr(inputs.get(v.name))) for v in variables)
    return hashlib.sha256(json.dumps([base, values]).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- which points share a mesh

_MESH_PARAMS = frozenset({"mesh_size", "layers", "refinement"})


def _reach(project: Project, variable: VariableDef) -> list[tuple[str, str]]:
    """``(path, parameter)`` of the varied quantity and of everything that follows it."""
    keys = [(variable.target_id, variable.target_param)]
    keys += project.dependents(variable.target_id, variable.target_param)
    found = [(project.find(node_id), name) for node_id, name in keys]
    return [(node.path, name) for node, name in found if node is not None]


def moves_geometry(project: Project, variable: VariableDef) -> bool:
    """Whether the variable changes a shape, so the operations must run again."""
    return any(path.startswith("/geometry/operations/") for path, _ in _reach(project, variable))


def fixed_operation(project: Project, variable: VariableDef) -> str | None:
    """The path of an operation the variable reaches that a study cannot run again, or None: only
    a body made with Create is rebuilt with its boundaries found again."""
    from stokes.geometry.model import is_implicit_operation

    for path, _ in _reach(project, variable):
        node = project.find(path) if path.startswith("/geometry/operations/") else None
        if node is not None and not is_implicit_operation(node.type):
            return path
    return None


def moves_mesh(project: Project, variable: VariableDef) -> bool:
    """Whether the variable changes the mesh: a shape or a cell size."""
    return any(
        path.startswith(("/geometry/", "/mesh/")) or name in _MESH_PARAMS
        for path, name in _reach(project, variable)
    )


def in_mesh_order(
    project: Project, study: StudyDefinition, points: Sequence[PointRequest]
) -> list[PointRequest]:
    """The points with those that share a mesh side by side, otherwise in table order: the mesh is
    then made once for each combination of shape and cell sizes."""
    names = [v.name for v in study.variables if moves_mesh(project, v)]
    first: dict[tuple[float | None, ...], int] = {}
    for place, point in enumerate(points):
        first.setdefault(tuple(point.inputs.get(n) for n in names), place)
    return sorted(points, key=lambda p: first[tuple(p.inputs.get(n) for n in names)])
