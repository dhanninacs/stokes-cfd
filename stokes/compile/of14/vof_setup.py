"""What a free-surface case cannot be, and how it is filled (ADR-0059): `vof`'s checks and its
`system/setFieldsDict`.

**The fill's keywords** were read from the install's `etc/caseDicts/annotated/setFieldsDict` and
the headers of the zone generators (`src/meshTools/zoneGenerators/volume/{box,cylinder,sphere,
insideSurface}`): version 14 takes `zones { <name> { type box|sphere|cylinder|insideSurface; ...;
values { ... } } }`, not the older `regions`. Each selects the cells whose **centre** is inside the
shape, so a start is as smooth as the mesh: the surface is a staircase of cells until the first
steps smooth it.
"""

from __future__ import annotations

import math
from typing import Any

from stokes.compile.errors import CompileInvalid, CompileUnsupported
from stokes.compile.foam import WORD_RE, Dict, Entry, Raw, Word
from stokes.compile.snapshot import CONSTRAINT_KINDS, PatchCondition, SolveSnapshot
from stokes.compile.two_phase import (
    ALPHA,
    ENGINE,
    ENGINES,
    FILL_SHAPES,
    HEAVY,
    KINDS,
    LIGHT,
    Fill,
    TwoPhaseCase,
)

from . import gpu_vof
from .boundaries import validate_openings, validate_patch

#: Where a body that is filled is staged; OpenFOAM looks a surface file up in `constant/geometry`.
FILL_SURFACE = "constant/geometry/fill.stl"

PRESSURE_KINDS = ("pressure_inlet", "pressure_outlet")
#: The length and radius, m, of the cylinder that stands for "below a level" when gravity is along
#: no axis: larger than any part, small enough that a double still resolves a nanometre.
_FAR = 1.0e4
#: The coordinate that stands for "no bound" in a box, as `setFields`' own description writes it.
_UNBOUNDED = 1.0e300


def case_of(snap: SolveSnapshot) -> TwoPhaseCase:
    """The two fluids, or the refusal when the snapshot has none."""
    if snap.engine not in ENGINES or snap.two_phase is None:
        raise CompileInvalid(
            f"{ENGINE} (or its GPU twin, {gpu_vof.ENGINE}) needs two fluids, and only they take "
            "them",
            details={"code": "compile.invalid", "engine": snap.engine},
        )
    return snap.two_phase


def inflow_density(case: TwoPhaseCase, condition: PatchCondition) -> float:
    """The density of what an opening lets in, kg/m3: the two fluids by their share."""
    share = condition.phase_fraction
    share = 1.0 if share is None else share
    return share * case.heavy.rho + (1.0 - share) * case.light.rho


# ---------------------------------------------------------------------- validation


def validate(snap: SolveSnapshot) -> None:
    """Everything this engine cannot do, refused by name before a file is printed."""
    case = case_of(snap)
    _validate_models(snap)
    if gpu_vof.on_gpu_vof(snap):
        gpu_vof.validate(snap)
    _validate_numbers(snap, case)
    _validate_fill(case.fill)
    if not snap.patches:
        raise CompileInvalid("a case needs at least one patch", details={"code": "compile.invalid"})
    seen: set[str] = set()
    for condition in snap.patches:
        if condition.name in seen or not WORD_RE.match(condition.name or ""):
            raise CompileInvalid(
                f"the patch name {condition.name!r} is used twice or is not an OpenFOAM word",
                details={"code": "compile.invalid", "patch": condition.name},
            )
        seen.add(condition.name)
        _validate_patch(condition, inflow_density(case, condition))
    validate_openings(snap.patches)
    for name in snap.monitor_patches:
        if name not in seen:
            raise CompileInvalid(
                f"monitor patch {name!r} is not one of the case's patches",
                details={"code": "compile.invalid", "patch": name},
            )


def _validate_models(snap: SolveSnapshot) -> None:
    """The models and solvers a free-surface run does not combine with."""
    wrong: tuple[tuple[bool, str, str], ...] = (
        (not snap.transient, "is always transient", "turn Transient simulation on"),
        (snap.energy, "solves no temperature", "turn the energy equation off"),
        (snap.species is not None, "carries no species", "use the species engine for mixing gases"),
        (
            snap.density_model != "constant",
            f"keeps each fluid's density constant ({snap.density_model} was asked for)",
            "choose a constant density; the buoyancy between the two fluids is solved",
        ),
        (
            snap.turbulence != "laminar",
            f"is laminar only for now ({snap.turbulence} was asked for)",
            "choose Laminar",
        ),
        (bool(snap.regions), "solves one region", "solve the fluid region alone"),
        (
            # gpuVoFFoam solves it on the GPU whatever the setting says (`gpu_vof`).
            snap.pressure_solver is not None and not gpu_vof.on_gpu_vof(snap),
            "solves its pressure on the CPU",
            "set the pressure solver to CPU",
        ),
        (
            snap.viscosity_law is not None,
            "needs a constant viscosity in both fluids",
            "choose a constant viscosity",
        ),
        (
            snap.initial is not None and snap.initial.potential,
            "does not start from potential flow",
            "start at rest or from values",
        ),
    )
    for applies, what, way_out in wrong:
        if applies:
            raise CompileUnsupported(
                f"a free surface between two fluids {what}: {way_out}",
                details={"code": "compile.unsupported", "engine": ENGINE, "limit": what},
            )


def _validate_numbers(snap: SolveSnapshot, case: TwoPhaseCase) -> None:
    def refuse(what: str) -> CompileInvalid:
        return CompileInvalid(what, details={"code": "compile.invalid", "engine": ENGINE})

    if isinstance(snap.cores, bool) or not 1 <= snap.cores <= 256:
        raise refuse(f"cores must be an integer from 1 to 256; got {snap.cores!r}")
    for what, value in (
        ("the time step", snap.delta_t),
        ("the end time", snap.end_time),
        ("the largest Courant number at the surface", case.max_interface_courant),
        *(
            (f"the {name} of {fluid.label}", value)
            for fluid in (case.heavy, case.light)
            for name, value in (("density", fluid.rho), ("viscosity", fluid.mu))
        ),
    ):
        if not math.isfinite(value) or value <= 0:
            raise refuse(f"{what} must be above zero; got {value}")
    if snap.write_interval < 1:
        raise refuse(f"write_interval must be at least 1; got {snap.write_interval}")
    if case.heavy.rho <= case.light.rho:
        raise refuse(
            f"{case.heavy.label} and {case.light.label} have the same density, so neither is the "
            "heavier one and gravity makes no surface: choose two different fluids"
        )
    if not math.isfinite(case.sigma) or case.sigma < 0:
        raise refuse(f"the surface tension must be zero or more; got {case.sigma}")
    if not all(math.isfinite(v) for v in case.gravity) or not any(case.gravity):
        raise refuse("a free surface needs gravity: set its direction and size (9.81 m/s2 down)")


def _validate_fill(fill: Fill) -> None:
    if fill.shape not in FILL_SHAPES or fill.inside not in (HEAVY, LIGHT):
        raise CompileInvalid(
            f"the fill {fill.shape!r} is not one of {', '.join(FILL_SHAPES)}",
            details={"code": "compile.invalid", "fill": fill.shape},
        )
    if fill.shape in ("sphere", "cylinder") and not 0 < fill.radius < math.inf:
        raise CompileInvalid(
            "the filled shape needs a radius above zero", details={"code": "compile.invalid"}
        )
    if fill.shape == "body" and not fill.surface.strip():
        raise CompileInvalid(
            "the body to fill has no surface", details={"code": "compile.invalid", "fill": "body"}
        )


def _validate_patch(condition: PatchCondition, rho: float) -> None:
    if condition.kind not in KINDS:
        raise CompileUnsupported(
            f"{condition.name!r} is a {condition.kind.replace('_', ' ')}, which a free-surface run "
            "cannot write; use a pressure outlet, an inlet or a wall",
            details={
                "code": "compile.unsupported",
                "kind": condition.kind,
                "patch": condition.name,
            },
        )
    validate_patch(condition, rho)
    if condition.pressure_profile is not None:
        raise CompileUnsupported(
            f"the pressure of {condition.name!r} varies in time, which a free-surface run cannot "
            "write; give it one pressure",
            details={"code": "compile.unsupported", "patch": condition.name},
        )
    fraction = condition.phase_fraction
    if condition.kind not in CONSTRAINT_KINDS and fraction is not None and not 0 <= fraction <= 1:
        raise CompileInvalid(
            f"the share of the heavier fluid at {condition.name!r} is between 0 and 1; "
            f"got {fraction}",
            details={"code": "compile.invalid", "patch": condition.name},
        )
    angle = condition.contact_angle
    if angle is not None and not 0 <= angle <= math.pi:
        raise CompileInvalid(
            f"the contact angle of {condition.name!r} is between 0 and 180 degrees",
            details={"code": "compile.invalid", "patch": condition.name},
        )


# ---------------------------------------------------------------------- the fill


def _value(phase: str) -> float:
    return 1.0 if phase == HEAVY else 0.0


def outside_value(fill: Fill) -> float:
    """`alpha.heavy` where the shape is not: the other fluid, or with no shape the filling one."""
    inside = _value(fill.inside)
    return inside if fill.shape == "none" else 1.0 - inside


def _point(values: tuple[float, float, float]) -> Raw:
    return Raw("(" + " ".join(repr(float(v)) for v in values) + ")")


def up_of(gravity: tuple[float, float, float]) -> tuple[float, float, float]:
    """The unit vector against gravity."""
    size = math.hypot(*gravity)
    x, y, z = (0.0 - g / size for g in gravity)
    return (x, y, z)


def _below(level: float, gravity: tuple[float, float, float]) -> tuple[Entry, ...]:
    """Everything below a level: a box open on five sides when gravity is along an axis, else a
    cylinder far larger than the case that ends at the level."""
    up = up_of(gravity)
    for axis, component in enumerate(up):
        if abs(component) == 1.0:
            low, high = [-_UNBOUNDED] * 3, [_UNBOUNDED] * 3
            (high if component > 0 else low)[axis] = level * component
            return (
                Entry("type", Word("box")),
                Entry("min", _point((low[0], low[1], low[2]))),
                Entry("max", _point((high[0], high[1], high[2]))),
            )
    top = (up[0] * level, up[1] * level, up[2] * level)
    bottom = (top[0] - up[0] * _FAR, top[1] - up[1] * _FAR, top[2] - up[2] * _FAR)
    return (
        Entry("type", Word("cylinder")),
        Entry("point1", _point(bottom)),
        Entry("point2", _point(top)),
        Entry("radius", _FAR),
    )


def _zone(case: TwoPhaseCase) -> tuple[Entry, ...]:
    fill = case.fill
    if fill.shape == "level":
        return _below(fill.level, case.gravity)
    if fill.shape == "box":
        return (
            Entry("type", Word("box")),
            Entry("min", _point(fill.low)),
            Entry("max", _point(fill.high)),
        )
    if fill.shape == "sphere":
        return (
            Entry("type", Word("sphere")),
            Entry("centre", _point(fill.centre)),
            Entry("radius", fill.radius),
        )
    if fill.shape == "cylinder":
        return (
            Entry("type", Word("cylinder")),
            Entry("point1", _point(fill.point1)),
            Entry("point2", _point(fill.point2)),
            Entry("radius", fill.radius),
        )
    return (
        Entry("type", Word("insideSurface")),
        Entry("surface", Word("closedTriSurface")),
        Entry("file", Raw('"' + FILL_SURFACE.rsplit("/", 1)[1] + '"')),
    )


def set_fields_dict(case: TwoPhaseCase) -> Dict:
    """`system/setFieldsDict`: the other fluid everywhere, then the filled shape's cells."""
    items: list[Any] = [Entry("defaultValues", Dict((Entry(ALPHA, outside_value(case.fill)),)))]
    if case.fill.shape != "none":
        values = Entry("values", Dict((Entry(ALPHA, _value(case.fill.inside)),)))
        items.append(Entry("zones", Dict((Entry("filled", Dict((*_zone(case), values))),))))
    return Dict(tuple(items))
