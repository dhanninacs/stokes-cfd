"""A mesh refined where a solution says it is too coarse (ADR-0070).

The refinement shape ``solution`` names a finished run and one of its fields. The agent compares
the field between neighbouring cells on its own disk (`stokes_agent.solution_sizes`) and asks for
half the size where it changes most, before the mesher runs. This module turns the record into that
step and refuses, with a sentence, a run that cannot be used. Headless.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from stokes.mesh.errors import MeshInvalid

if TYPE_CHECKING:  # pragma: no cover - typing only
    from stokes.api.session import Session

STEP = "solutionSizes"
FIELD_RE = re.compile(r"[A-Za-z][A-Za-z0-9_.]{0,63}")


def _refuse(why: str) -> MeshInvalid:
    return MeshInvalid(
        f"the mesh cannot follow that run: {why}",
        details={"code": "mesh.invalid", "parameter": "run"},
    )


def solution_control(
    session: Session, region: dict[str, Any], host: str, base: float
) -> dict[str, Any]:
    """The step's own facts: the run's job on the host, its field, how much and how small."""
    from stokes.run.store import RunStore

    record: Any = RunStore.of(session).record(region["run"])
    if record is None:
        raise _refuse(f"there is no run {region['run']!r}; run.list lists them")
    name = record.name or record.id
    if not record.successful or not record.job or record.kind != "simulation":
        raise _refuse(f"{name} is {record.state.replace('_', ' ')}, and only a finished solve will")
    if (record.host or "local") != host:
        raise _refuse(f"{name} is on {record.host}, and the mesh is made on {host}")
    if not FIELD_RE.fullmatch(region["field"]):
        raise _refuse(f"{region['field']!r} is not the name of a field")
    return {
        "job": str(record.job),
        "field": region["field"],
        "share": region["share"],
        "smallest": float(region["size"]),
        "base": base,
        **({"coarsen": True} if region.get("coarsen") else {}),
    }


def solution_step(control: dict[str, Any]) -> dict[str, Any]:
    """The agent's action, before the mesher reads the sizes."""
    return {
        "name": STEP,
        "argv": [],
        "timeout_s": 1800,
        "action": {"op": "solution_sizes", **control},
    }
