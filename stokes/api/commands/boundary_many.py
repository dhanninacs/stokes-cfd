"""``boundary.set_many`` and ``boundary.copy``: one change to several boundaries, as one undo step
and one journal record (ADR-0022 addendum 2026-12-15).

``boundary.set_many`` gives several boundaries the same values (and, when asked, the same kind).
``boundary.copy`` gives others what one boundary holds: its kind, the values that kind uses now
(expressions as expressions, so a copied ``U_in * 2`` follows ``U_in``) and its time profiles; or,
with ``only``, just the named values. What belongs to one place is never copied: the tag and its
faces, the partner, the layer and mesh-size overrides, the name.

Both are atomic: one boundary that cannot take a value (a pressure outlet given a velocity) refuses
the whole change and names the boundary. The checks are ``boundary.set``'s own.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any

from stokes.api.commands.boundary import (
    Lister,
    available,
    drop_profiles,
    recolour,
    rules_check,
    typed_boundary,
    uses_of,
)
from stokes.api.commands.setup_plan import Plan, ref_node
from stokes.api.registry import CommandContext, ParamDef, command
from stokes.errors import ValidationError
from stokes.geometry.model import TAG_TYPE
from stokes.model import QuantityValue
from stokes.physics.conditions import InvalidValue
from stokes.physics.conditions.catalogue import ConditionSpec
from stokes.physics.conditions.catalogue import kind as catalogue_kind

if TYPE_CHECKING:
    from stokes.model import Node, Project

NOT_COPIED = frozenset({"partner"})
"""A value that names one other boundary: two boundaries cannot share it."""
MAX_BOUNDARIES = 1000

BOUNDARIES = ParamDef(
    "boundaries",
    "array",
    description="The boundaries to change: ids or paths.",
)


def _targets(project: Project, refs: Sequence[Any], what: str) -> list[Node]:  # Any: JSON
    """The distinct boundary nodes named, in the order given."""
    if not refs or len(refs) > MAX_BOUNDARIES or not all(isinstance(ref, str) for ref in refs):
        raise ValidationError(
            f"{what} is a list of 1 to {MAX_BOUNDARIES} boundaries (ids or paths)",
            details={"parameter": what},
        )
    found: dict[str, Node] = {}
    for ref in refs:
        node = typed_boundary(project, ref)
        found.setdefault(node.id, node)
    return list(found.values())


def _apply(
    plan: Plan,
    node: Node,
    spec: ConditionSpec,
    given: dict[str, Any],  # Any: JSON values
) -> Callable[[Project], None]:
    """Plan one boundary's change as ``boundary.set`` does, and return its value check. A refusal
    names the boundary, since the caller gave several."""
    try:
        uses = uses_of(spec, node.params, given)
    except InvalidValue as exc:
        raise InvalidValue(
            f"{node.name}: {exc.message}", details={**exc.details, "boundary": node.id}
        ) from exc
    if spec.id != node.params.get("kind"):
        plan.set(node.id, "kind", spec.id)
        recolour(plan, ref_node(plan.project, node, "tag", TAG_TYPE), spec.color)
    drop_profiles(plan, node, spec.id, given)
    for name, value in given.items():
        plan.set(node.id, name, value)
    plan.boundary_changed(node)
    return rules_check(node.id, uses)


def _push(plan: Plan, checks: Sequence[Callable[[Project], None]]) -> int:
    def check(project: Project) -> None:
        for one in checks:
            one(project)

    return int(plan.push(check=check))


def _reply(ctx: CommandContext, nodes: Sequence[Node], changed: int) -> dict[str, Any]:  # Any: JSON
    lister = Lister(ctx)
    return {"boundaries": [lister.entry(node) for node in nodes], "changed": changed}


@command(
    "boundary.set_many",
    params=(
        BOUNDARIES,
        ParamDef(
            "values",
            "object",
            required=False,
            description="The values every one of them takes, as boundary.set takes them.",
        ),
        ParamDef("kind", "string", required=False, description="A condition kind for all of them."),
    ),
)
def boundary_set_many(
    ctx: CommandContext,
    boundaries: list[Any],  # Any: JSON, checked by hand
    values: dict[str, Any] | None = None,  # Any: JSON values
    kind: str | None = None,
) -> dict[str, Any]:  # Any: JSON
    """Give several boundaries the same values, and the same kind when one is given, as one undo
    step. Refused whole, naming the boundary, when one of them does not use a value."""
    plan = Plan(ctx)
    nodes = _targets(plan.project, boundaries, "boundaries")
    given = dict(values or {})
    if not given and kind is None:
        raise ValidationError("give values or a kind to set", details={"parameter": "values"})
    if "partner" in given:
        raise InvalidValue(
            "a partner is one boundary's own; set it with boundary.set",
            details={"parameter": "partner"},
        )
    chosen = available(kind) if kind is not None else None
    checks = [
        _apply(plan, node, chosen or catalogue_kind(str(node.params.get("kind"))), given)
        for node in nodes
    ]
    plan.label = f"edit {len(nodes)} boundaries"
    return _reply(ctx, nodes, _push(plan, checks))


def _given_back(stored: Any) -> Any:  # Any: a stored parameter value, then JSON
    """A stored value as a command takes it: the expression it was given as, else the SI value."""
    if isinstance(stored, QuantityValue):
        return stored.expr if stored.expr is not None else stored.value
    return copy.deepcopy(stored)


@command(
    "boundary.copy",
    params=(
        ParamDef("source", "string", description="The boundary to copy from: id or path."),
        ParamDef("to", "array", description="The boundaries that take its values: ids or paths."),
        ParamDef(
            "only",
            "array",
            required=False,
            description="Copy these values only, by parameter name, and keep each target's kind; "
            "by default the kind and every value it uses.",
        ),
    ),
)
def boundary_copy(
    ctx: CommandContext,
    source: str,
    to: list[Any],  # Any: JSON, checked by hand
    only: list[Any] | None = None,  # Any: JSON, checked by hand
) -> dict[str, Any]:  # Any: JSON
    """Copy a boundary's kind, the values it uses and its time profiles to others, as one undo
    step; with ``only``, just those values. The faces, the partner and the mesh overrides stay each
    boundary's own."""
    plan = Plan(ctx)
    project = plan.project
    origin = typed_boundary(project, source)
    nodes = [node for node in _targets(project, to, "to") if node.id != origin.id]
    if not nodes:
        raise ValidationError(
            f"{origin.name} cannot be copied to itself only", details={"parameter": "to"}
        )
    spec = catalogue_kind(str(origin.params.get("kind")))
    in_use = [use.name for use in spec.uses(origin.params) if use.name not in NOT_COPIED]
    names = in_use
    if only is not None:
        unknown = [str(name) for name in only if name not in in_use]
        if unknown or not only:
            raise InvalidValue(
                f"{origin.name} has no {', '.join(unknown) or 'values'} to copy; it uses "
                f"{', '.join(in_use) or 'none'}",
                details={"parameter": "only", "boundary": origin.id},
            )
        names = [str(name) for name in only]
    given = {name: _given_back(origin.params.get(name)) for name in names}
    given = {name: value for name, value in given.items() if value is not None}
    checks = []
    for node in nodes:
        kind = spec if only is None else catalogue_kind(str(node.params.get("kind")))
        checks.append(_apply(plan, node, kind, given))
        _copy_profiles(plan, origin, node, names if only is not None else None)
    plan.label = f"copy {origin.name} to {len(nodes)} " + (
        "boundary" if len(nodes) == 1 else "boundaries"
    )
    return {**_reply(ctx, nodes, _push(plan, checks)), "copied": sorted(given)}


def _copy_profiles(plan: Plan, origin: Node, node: Node, only: list[str] | None) -> None:
    """The source's time profiles: all of them with its kind, or those of the named values."""
    held = origin.params.get("profiles")
    theirs = held if isinstance(held, dict) else {}
    own = node.params.get("profiles")
    kept = dict(own) if isinstance(own, dict) and only is not None else {}
    for name in only if only is not None else list(theirs):
        kept.pop(name, None)
        if name in theirs:
            kept[name] = copy.deepcopy(theirs[name])
    if (kept or None) != (own or None):
        plan.set(node.id, "profiles", kept or None)
