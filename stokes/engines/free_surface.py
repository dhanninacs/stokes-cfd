"""The free-surface engine's catalogue entry and the settings it needs (ADR-0059).

The writer is `stokes.compile.of14.vof`; the condition kinds it expresses are
`stokes.compile.two_phase.KINDS`, taken from there so a kind is never offered that the writer then
refuses.

Import rule: the standard library and `stokes.compile.two_phase`.
"""

from __future__ import annotations

from typing import Any

from stokes.compile.two_phase import ENGINE as FREE_SURFACE_ENGINE
from stokes.compile.two_phase import ENGINES as FREE_SURFACE_ENGINES
from stokes.compile.two_phase import GPU_ENGINE as GPU_FREE_SURFACE_ENGINE
from stokes.compile.two_phase import GPU_KINDS as GPU_FREE_SURFACE_KINDS
from stokes.compile.two_phase import KINDS as FREE_SURFACE_KINDS

__all__ = [
    "ENGINE_SPEC",
    "FREE_SURFACE_ENGINE",
    "FREE_SURFACE_ENGINES",
    "FREE_SURFACE_KINDS",
    "GPU_ENGINE_SPEC",
    "GPU_FREE_SURFACE_ENGINE",
    "GPU_FREE_SURFACE_KINDS",
    "STANDARD_GRAVITY",
    "with_free_surface_settings",
]

#: m/s2, down in the viewport, whose vertical is y: the standard acceleration (9.80665, CGPM 1901),
#: rounded as OpenFOAM's tutorials do.
STANDARD_GRAVITY = (0.0, -9.81, 0.0)

ENGINE_SPEC: dict[str, str] = {
    "label": "OpenFOAM 14 · Two fluids with a free surface",
    "why": "Two fluids that do not mix, such as water and air, and the surface between them "
    "(OpenFOAM's incompressibleVoF, the volume-of-fluid method): filling, draining, sloshing, dam "
    "breaks, jets and drops, with surface tension and a contact angle on walls. Always transient, "
    "laminar, constant densities, no temperature. The surface is about two cells thick, so make "
    "the cells small where it moves; the time step follows its speed.",
}


#: gpuVoFFoam's entry (ADR-0062 M4): the same case on one GPU, within what that program reads.
GPU_ENGINE_SPEC: dict[str, str] = {
    "label": "gpuVoFFoam · Two fluids with a free surface on the GPU (NVIDIA, experimental)",
    "why": "The free-surface case with its time step on one NVIDIA GPU (gpuVoFFoam): the phase "
    "fraction, MULES and the PISO flow. Experimental: the program is not on its repository's "
    "default branch yet, and it has been checked against foamRun on one small case only. Walls, "
    "openings "
    "(pressure outlets and inlets) and 2D cases; laminar, one core, a mesh measured orthogonal, "
    "a contact angle of 90 degrees; no inlets, slip walls or symmetry. Monitors are read after "
    "the run. Its README has it at 2.8 to 7.8 times eight CPU cores from 145,000 to 580,000 "
    "cells, and slower than one core below about 10,000. Needs gpuVoFFoam on the host and the "
    "CUDA 12 runtime.",
}


def with_free_surface_settings(wanted: dict[str, Any], current: Any) -> None:
    """What choosing a free-surface engine also sets, in place, unless the caller said otherwise:
    a transient run whose time step adapts, the models it cannot combine with off, and gravity when
    the settings have none (a free surface needs one). Moving between the two free-surface engines
    sets nothing."""
    if (
        wanted.get("engine") not in FREE_SURFACE_ENGINES
        or current.get("engine") in FREE_SURFACE_ENGINES
    ):
        return
    for name, value in (
        ("transient", True),
        ("adjustable_time_step", True),
        ("max_courant", 0.5),
        ("turbulence", "laminar"),
        ("pressure_solver", "cpu"),
    ):
        wanted.setdefault(name, value)
    held = [float(getattr(v, "value", v) or 0.0) for v in current.get("gravity") or ()]
    if "gravity" not in wanted and not any(held):
        wanted["gravity"] = list(STANDARD_GRAVITY)
