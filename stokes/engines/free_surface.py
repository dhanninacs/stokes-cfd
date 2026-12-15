"""The free-surface engine's catalogue entry and the settings it needs (ADR-0059).

The writer is `stokes.compile.of14.vof`; the condition kinds it expresses are
`stokes.compile.two_phase.KINDS`, taken from there so a kind is never offered that the writer then
refuses.

Import rule: the standard library and `stokes.compile.two_phase`.
"""

from __future__ import annotations

from typing import Any

from stokes.compile.two_phase import ENGINE as FREE_SURFACE_ENGINE
from stokes.compile.two_phase import KINDS as FREE_SURFACE_KINDS

__all__ = [
    "ENGINE_SPEC",
    "FREE_SURFACE_ENGINE",
    "FREE_SURFACE_KINDS",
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


def with_free_surface_settings(wanted: dict[str, Any], current: Any) -> None:
    """What choosing the free-surface engine also sets, in place, unless the caller said otherwise:
    a transient run whose time step adapts, the models it cannot combine with off, and gravity when
    the settings have none (a free surface needs one)."""
    if wanted.get("engine") != FREE_SURFACE_ENGINE or current.get("engine") == FREE_SURFACE_ENGINE:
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
