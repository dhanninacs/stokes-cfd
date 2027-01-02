"""The thick-fluid start of steady natural convection in a closed space (ADR-0022 addendum
2027-01-01).

Solved from rest, the flow a hot and a cold wall drive in a closed box blew up on FoamWin 14 from a
Rayleigh number of 1e5 (a 40 x 40 box, `nan` within 200 iterations), whatever the convection scheme,
the starting temperature or the gravity's ramp. Started from a flow that already turns it converged.
So the case is solved twice: :data:`ITERATIONS` iterations of a fluid :data:`FACTOR` times as
viscous and as conductive (the same Prandtl number), then the real one from there.

**Measured** (iterations to residuals of 1e-6, the first 50 included): Ra 1e4 763, 1e5 749, 1e6
1,477. Twenty iterations were too few at Ra 1e5. Ra 1e7 needs a finer mesh than was tried and is not
covered.

The thicker fluid's files are written beside the case's own, with the ending :data:`ENDING`; the
agent puts them in place, runs the solver, puts the case's own back and takes the fields
(`stokes_agent.start_up`). Pure.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from stokes.compile.errors import CompileUnsupported
from stokes.compile.snapshot import SolveSnapshot

from .boundaries import closed

ITERATIONS = 50
FACTOR = 100.0
#: What the thicker fluid's files end in; the agent knows the same word and the same two files.
ENDING = ".startUp"
FILES = ("system/controlDict", "constant/physicalProperties")
OP = "start_up"


def natural_convection(snap: SolveSnapshot) -> bool:
    """Whether only buoyancy drives this steady, laminar flow, in a closed space of one fluid."""
    return (
        not snap.transient
        and snap.density_model == "boussinesq"
        and any(component != 0.0 for component in snap.gravity)
        and snap.turbulence == "laminar"
        and snap.viscosity_law is None
        and not (snap.zones or snap.regions or snap.species or snap.two_phase)
        and closed(snap.patches)
        and all(p.kind not in ("velocity_inlet", "mass_flow_inlet") for p in snap.patches)
        and all(p.wall_velocity is None and p.rotation_speed is None for p in snap.patches)
    )


def asked(snap: SolveSnapshot) -> bool:
    return snap.initial is not None and snap.initial.start_up


def validate(snap: SolveSnapshot) -> None:
    if asked(snap) and not natural_convection(snap):
        raise CompileUnsupported(
            "only steady, laminar natural convection in a closed space starts from a thicker fluid",
            details={"code": "compile.unsupported", "engine": snap.engine, "initial": "start_up"},
        )


def thicker(snap: SolveSnapshot) -> SolveSnapshot:
    """The fluid the run starts with; its Prandtl number is the real one's."""
    return replace(
        snap,
        mu=snap.mu * FACTOR,
        nu=snap.nu * FACTOR,
        kappa=snap.kappa * FACTOR,
        iterations=ITERATIONS,
        write_interval=ITERATIONS,
    )


def steps(solver: str) -> list[dict[str, Any]]:
    """The three steps before the solve (and before any decomposition)."""

    def action(name: str, stage: str) -> dict[str, Any]:
        return {
            "name": name,
            "argv": [],
            "timeout_s": 900,
            "action": {"op": OP, "stage": stage},
        }

    return [
        action("thickFluid", "begin"),
        {"name": "startUp", "argv": ["foamRun", "-solver", solver], "timeout_s": 7200},
        action("startFields", "end"),
    ]
