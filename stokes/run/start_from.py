"""Which finished run a new one starts from, and how (``run.start``'s ``start_from``; ADR-0022
addendum 2026-12-15).

A resume continues the same case. This starts a **new** case, with the model's present conditions,
models and schemes, from the cell values a finished run last wrote: on the same mesh they are taken
as they are, on another they are interpolated with OpenFOAM's `mapFieldsPar`. The agent does the
work on its own disk (``stokes_agent.start_fields``); this module refuses what cannot work, with a
sentence, before a job is made. Headless.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from stokes.run.errors import SolveInvalid

if TYPE_CHECKING:
    from stokes.compile.snapshot import SolveSnapshot
    from stokes.run.store import RunStore

CODE = "run.no_start"


@dataclass(frozen=True)
class StartSource:
    """The run, its job on the host, and ``same`` or ``map`` for the mesh."""

    run: str
    job: str
    mode: str


def start_source(
    store: RunStore, run: str, host: str, mesh_job: str, snap: SolveSnapshot
) -> StartSource:
    """The source for ``start_from``, or ``run.no_start`` saying why it cannot be one."""
    record: Any = store.record(run)
    if record is None:
        raise SolveInvalid(
            f"there is no run {run!r} to start from; run.list lists them",
            code=CODE,
            details={"run": run},
        )
    name = record.name or record.id
    why = ""
    if not record.successful or not record.job or record.kind != "simulation":
        why = f"it is {record.state.replace('_', ' ')}, and only a finished solve has fields"
    elif record.engine == "of14.external":
        why = "it is an imported case's, whose patches and fields are its own"
    elif snap.two_phase is not None and record.engine != snap.engine:
        why = "it has one fluid, so it does not say where the surface is"
    elif (record.host or "local") != host:
        why = f"its fields are on {record.host}, and this run is on {host}; run on the same host"
    elif record.mesh_job != mesh_job and snap.regions:
        why = "the mesh has changed, and a case of several regions cannot be mapped to another mesh"
    if why:
        raise SolveInvalid(
            f"{name} cannot be the start of this run: {why}", code=CODE, details={"run": record.id}
        )
    return StartSource(record.id, record.job, "same" if record.mesh_job == mesh_job else "map")


def without_start(snap: SolveSnapshot) -> SolveSnapshot:
    """The case without a potential-flow start, which would write over the fields taken."""
    if snap.initial is None or not snap.initial.potential:
        return snap
    return replace(snap, initial=replace(snap.initial, potential=False))
