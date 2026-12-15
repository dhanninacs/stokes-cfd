"""Which solver takes which flow condition (ADR-0022 addendum 2026-12-15).

OpenFOAM's own solvers read every condition this package writes. The GPU and coupled solvers and
the adjoint read their own short lists (their support matrices), so a case that asks them for more
is refused here **by name**, before a file is written: a moving wall written as a still one, or a
convective wall as an adiabatic one, would run and answer another question.

A pure function over the snapshot's patches; the writers call it.
"""

from __future__ import annotations

from collections.abc import Sequence

from stokes.compile.errors import CompileUnsupported
from stokes.compile.snapshot import InitialFields, PatchCondition

#: The patch fields that ask for a condition only OpenFOAM's own solvers have, in words.
_FEATURES: tuple[tuple[str, str], ...] = (
    ("wall_velocity", "a moving wall"),
    ("rotation_speed", "a rotating wall"),
    ("roughness_height", "a rough wall"),
    ("inlet_profile", "a developed inlet profile"),
    ("swirl", "a swirling inlet"),
    ("total_pressure", "a pressure inlet"),
)


def used_by(condition: PatchCondition) -> list[str]:
    """The conditions of `_FEATURES` a patch asks for, and a convective wall, in words."""
    found = [words for name, words in _FEATURES if getattr(condition, name) is not None]
    if condition.kind == "mass_flow_outlet":
        found.append("a mass-flow outlet")
    if condition.thermal == "convection":
        found.append("a wall with convection")
    return found


def refuse_openfoam_only(
    patches: Sequence[PatchCondition],
    initial: InitialFields | None,
    solver: str,
    alternative: str,
    engine: str,
) -> None:
    """Refuse, naming the patch and the condition, what ``solver`` has no condition for."""
    for condition in patches:
        for words in used_by(condition):
            raise CompileUnsupported(
                f"{solver} has no condition for {words} ({condition.name!r}); {alternative}",
                details={
                    "code": "compile.unsupported",
                    "engine": engine,
                    "patch": condition.name,
                    "condition": words,
                },
            )
    if initial is not None and initial.potential:
        raise CompileUnsupported(
            f"{solver} does not start from potential flow; start from the inlets, from values or "
            f"at rest, or {alternative}",
            details={"code": "compile.unsupported", "engine": engine, "initial": "potential"},
        )
