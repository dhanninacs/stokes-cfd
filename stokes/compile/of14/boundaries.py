"""The boundary condition table: what each kind of patch says in `0/U` and `0/p`
(docs/05 §2, T-212).

One place for the mapping, because it is the part a reviewer must be able to check against the
documentation line by line, and because a condition written with the wrong `type` is a case that
runs and
means something else — the worst kind of bug in a CFD tool.

Every `type` word here was verified against the installed tutorials or `$FOAM_ETC` (see
`.coordination/T200-INVENTORY.md`); none is from memory. The conditions of ADR-0022's 2026-12-15
addendum were read from their own headers in OpenFOAM 14 (`src/finiteVolume/fields/fvPatchFields/
derived`: `translatingWallVelocity`, `rotatingWallVelocity`, `flowRateInletVelocity` with its
`profile`, `swirlFlowRateInletVelocity`, `flowRateOutletVelocity`, `totalPressure`) and run on
FoamWin (`tests/engine/test_flow_conditions_engine.py`).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import TYPE_CHECKING

from stokes.compile.errors import CompileInvalid, CompileUnsupported
from stokes.compile.foam import Dict, Entry, Raw, Word
from stokes.compile.snapshot import (
    CONSTRAINT_KINDS,
    DEVICE_KINDS,
    SYMMETRY_PATCH_TYPE,
    SYMMETRY_PATCH_TYPE_NONPLANAR,
)

from .sliding import moving_slip, moving_wall
from .time_functions import function1, scaled_vector, start_value, uniform_fixed_value
from .zones import turning_wall

if TYPE_CHECKING:  # pragma: no cover - typing only
    from stokes.compile.snapshot import PatchCondition
    from stokes.physics.conditions.profiles import TimeProfile


def _vector(values: tuple[float, float, float]) -> Raw:
    """A vector through `Raw`: the printer has no vector node, and `uniform (0 0 0)` is one line."""
    x, y, z = values
    return Raw(f"uniform ({x} {y} {z})")


def _at_start(
    velocity: tuple[float, float, float], profile: TimeProfile
) -> tuple[float, float, float]:
    """The velocity at time zero: the direction of ``velocity`` (direction x mean) at the
    profile's first speed."""
    length = sum(c * c for c in velocity) ** 0.5
    speed = start_value(profile)
    if length == 0.0:
        return (0.0, 0.0, 0.0)
    x, y, z = (float(f"{c / length * speed:.12g}") for c in velocity)
    return (x, y, z)


#: OpenFOAM 14's functions of the normalised distance to the wall, by the snapshot's profile.
_PROFILES = {"laminar": "laminarBL", "turbulent": "turbulentBL"}


def _flow_rate(condition: PatchCondition, rho: float) -> tuple[Entry, ...]:
    """What fixes an inlet's flow, as `flowRateInletVelocity` names it: the mass flow (with the
    density the solver falls back to), the volume flow, or the mean speed; each may be a function of
    time."""
    if condition.kind == "mass_flow_inlet":
        if condition.mass_flow is None:
            raise CompileInvalid(f"the inlet {condition.name!r} has no mass flow")
        # A mass flow that varies in time is the same keyword holding a function of time
        # (ADR-0022 addendum 2026-11-24); `constant <kg/s>` is that function's constant form.
        flow = (
            function1(condition.mass_flow_profile)
            if condition.mass_flow_profile is not None
            else Raw(f"constant {condition.mass_flow}")
        )
        return (Entry("massFlowRate", flow), Entry("rhoInlet", rho))
    if condition.volume_flow is not None:
        volume = (
            function1(condition.volume_flow_profile)
            if condition.volume_flow_profile is not None
            else Raw(f"constant {condition.volume_flow}")
        )
        return (Entry("volumetricFlowRate", volume),)
    if condition.velocity_profile is not None:
        return (Entry("meanVelocity", function1(condition.velocity_profile)),)
    speed = condition.normal_speed
    if speed is None:
        speed = math.hypot(*(condition.velocity or (0.0, 0.0, 0.0)))
    return (Entry("meanVelocity", Raw(f"constant {float(f'{speed:.12g}')}")),)


def _shaped_inlet(condition: PatchCondition, rho: float) -> Dict:
    """An inlet with a developed profile or a swirl, at its own flow rate.

    The developed profile is the header's `profile` in the distance to the nearest wall patch over
    the largest such distance: `laminarBL` is `y (2 - y)`, exact for a round pipe and between
    parallel plates; `turbulentBL` is `y^(1/7)`. The swirl is `omega` about the patch's own centre
    and inward normal (`swirlFlowRateInletVelocity`'s defaults), right-handed along the inflow.
    """
    if condition.swirl is not None:
        if condition.inlet_profile is not None:
            raise CompileUnsupported(
                f"the inlet {condition.name!r} has both a developed profile and a swirl, which "
                "OpenFOAM writes with different conditions: choose one of them",
                details={"code": "compile.unsupported", "patch": condition.name},
            )
        return Dict(
            (
                Entry("type", Word("swirlFlowRateInletVelocity")),
                *_flow_rate(condition, rho),
                Entry("radialVelocity", Raw("constant 0")),
                Entry("omega", Raw(f"constant {condition.swirl} [rad/s]")),
            )
        )
    shape = _PROFILES.get(condition.inlet_profile or "")
    if shape is None:
        raise CompileInvalid(
            f"the inlet {condition.name!r} has an unknown profile {condition.inlet_profile!r}",
            details={"code": "compile.invalid", "patch": condition.name},
        )
    return Dict(
        (
            Entry("type", Word("flowRateInletVelocity")),
            *_flow_rate(condition, rho),
            Entry("profile", Word(shape)),
        )
    )


def _wall_velocity(condition: PatchCondition) -> Dict:
    """A wall's `0/U`: still, sliding along itself, or turning. Both moving conditions remove the
    part of the velocity normal to each face, so no fluid crosses the wall."""
    if condition.moves:
        return moving_wall()
    if condition.mrf_zone is not None:
        return turning_wall(condition.mrf_zone)
    if condition.wall_velocity is not None:
        x, y, z = condition.wall_velocity
        return Dict(
            (
                Entry("type", Word("translatingWallVelocity")),
                Entry("U", Raw(f"constant ({x} {y} {z})")),
            )
        )
    if condition.rotation_speed is not None:
        ax, ay, az = condition.rotation_axis or (0.0, 0.0, 1.0)
        ox, oy, oz = condition.rotation_origin or (0.0, 0.0, 0.0)
        return Dict(
            (
                Entry("type", Word("rotatingWallVelocity")),
                Entry("origin", Raw(f"({ox} {oy} {oz})")),
                Entry("axis", Raw(f"({ax} {ay} {az})")),
                Entry("omega", Raw(f"constant {condition.rotation_speed} [rad/s]")),
            )
        )
    return Dict((Entry("type", Word("noSlip")),))


def _inlet_velocity(condition: PatchCondition, rho: float) -> Dict:
    """The `0/U` entry of a mass-flow or velocity inlet, constant or varying in time."""
    if condition.inlet_profile is not None or condition.swirl is not None:
        return _shaped_inlet(condition, rho)
    if condition.kind == "mass_flow_inlet":
        return Dict((Entry("type", Word("flowRateInletVelocity")), *_flow_rate(condition, rho)))
    if condition.velocity is None:
        # `validate_patch` refuses this too; kept here so the function is total on its own.
        raise CompileInvalid(f"the inlet {condition.name!r} has no velocity")
    if condition.volume_flow is not None:
        # A volumetric-flow inlet (ADR-0022 addendum 2026-12-15): the solver divides the flow by
        # the MESHED patch's own area, so a snapped opening still carries exactly this flow.
        return Dict(
            (
                Entry("type", Word("flowRateInletVelocity")),
                *_flow_rate(condition, rho),
                Entry("value", _vector(condition.velocity)),
            )
        )
    if condition.normal_speed is not None:
        # Faces on several planes: each face's own inward normal (`surfaceNormalFixedValue`, read
        # from its header in OpenFOAM 14: `refValue` is positive outward). It has no function of
        # time, so a varying speed on such an inlet is refused rather than written as one vector.
        if condition.velocity_profile is not None:
            raise CompileUnsupported(
                f"the inlet {condition.name!r} faces several ways and its speed varies in time; "
                "give it a constant speed, or split it into one boundary per plane",
                details={"code": "compile.unsupported", "patch": condition.name},
            )
        return Dict(
            (
                Entry("type", Word("surfaceNormalFixedValue")),
                Entry("refValue", Raw(f"uniform {-condition.normal_speed}")),
            )
        )
    if condition.velocity_profile is not None:
        # The direction stays; the speed follows the profile (`velocity` is direction x mean).
        return uniform_fixed_value(
            scaled_vector(condition.velocity_profile, condition.velocity),
            _vector(_at_start(condition.velocity, condition.velocity_profile)).text,
        )
    return Dict((Entry("type", Word("fixedValue")), Entry("value", _vector(condition.velocity))))


def _device_velocity(condition: PatchCondition) -> Dict:
    """`0/U` of a device half: OpenFOAM 14's `flowRateOutletVelocity` at the intake and
    `flowRateInletVelocity` at the exhaust, each with the device's `volumetricFlowRate` (m3/s;
    keywords from the conditions' own headers), so the same air leaves and comes back."""
    flow = float(condition.volume_flow or 0.0)
    word = (
        "flowRateOutletVelocity" if condition.kind == "device_intake" else "flowRateInletVelocity"
    )
    return Dict(
        (
            Entry("type", Word(word)),
            Entry("volumetricFlowRate", Raw(f"constant {flow}")),
            Entry("value", _vector((0.0, 0.0, 0.0))),
        )
    )


def _validate_device(condition: PatchCondition) -> None:
    """A device half needs its partner's patch and an airflow above zero."""
    if not condition.partner_patch:
        raise CompileInvalid(
            f"the {condition.kind.replace('_', ' ')} {condition.name!r} has no partner; pair it "
            "with the other half of its device",
            details={"code": "compile.invalid", "patch": condition.name},
        )
    flow = condition.volume_flow
    if flow is None or not (0 < flow < float("inf")):
        raise CompileInvalid(
            f"the device {condition.name!r} needs an airflow above zero (set it on the exhaust)",
            details={"code": "compile.invalid", "patch": condition.name},
        )
    heat = condition.heat
    if heat is not None and not (0 <= heat < float("inf")):
        raise CompileInvalid(
            f"the device exhaust {condition.name!r} needs a heat of zero or more",
            details={"code": "compile.invalid", "patch": condition.name},
        )


def velocity_field(  # noqa: PLR0911 - one return per condition kind
    condition: PatchCondition, rho: float = 1.0
) -> Dict:
    """The `0/U` entry for one patch.

    A mass-flow inlet is `flowRateInletVelocity` with `massFlowRate constant <kg/s>` and a
    `rhoInlet` (keywords read from `fluid/squareBend` in the OpenFOAM 14 tutorials): the solver
    takes the density from the field where there is one and from `rhoInlet` where there is not,
    which is the incompressible case.
    """
    kind = condition.kind
    if kind in ("mass_flow_inlet", "velocity_inlet"):
        return _inlet_velocity(condition, rho)
    if kind in DEVICE_KINDS:
        return _device_velocity(condition)
    if kind == "mass_flow_outlet":
        # The extrapolated velocity, scaled to the flow asked for (`flowRateOutletVelocity`).
        return Dict(
            (
                Entry("type", Word("flowRateOutletVelocity")),
                Entry("massFlowRate", Raw(f"constant {float(condition.mass_flow or 0.0)}")),
                Entry("rhoOutlet", rho),
                Entry("value", _vector((0.0, 0.0, 0.0))),
            )
        )
    if kind in ("pressure_outlet", "pressure_inlet"):
        # **`pressureInletOutletVelocity`**: at an outlet the flow can reverse, and this
        # condition lets
        # it come back in instead of the solver failing or inventing a value.
        return Dict(
            (
                Entry("type", Word("pressureInletOutletVelocity")),
                # A pressure inlet starts from a share of its loss-free speed, never from rest
                # (`stokes.run.flow_conditions.START_SHARE` has the measurement).
                Entry("value", _vector(condition.velocity or (0.0, 0.0, 0.0))),
            )
        )
    if kind in ("wall", "unassigned"):
        return _wall_velocity(condition)
    if kind == "slip_wall":
        return moving_slip() if condition.moves else Dict((Entry("type", Word("slip")),))
    if kind in CONSTRAINT_KINDS:
        return Dict((Entry("type", Word(condition.patch_type)),))
    raise CompileUnsupported(
        f"no velocity condition for patch kind {kind!r}",
        details={"code": "compile.unsupported", "kind": kind, "patch": condition.name},
    )


def pressure_field(  # noqa: PLR0911 - one return per condition kind
    condition: PatchCondition, rho: float
) -> Dict:
    """The `0/p` entry for one patch.

    **`p` in an incompressible solver is `p/rho`**, so a gauge pressure in pascals is divided by the
    density before it is written. Writing the pascals directly is a factor-of-rho error in the
    answer
    rather than a crash, which is exactly why the division is here rather than left to the caller.
    """
    kind = condition.kind
    if kind in ("velocity_inlet", "mass_flow_inlet", "mass_flow_outlet", *DEVICE_KINDS):
        return Dict((Entry("type", Word("zeroGradient")),))
    if kind == "pressure_inlet":
        # `p = p0 - |U|^2 / 2` on inflow, all in p/rho.
        p0 = Raw(f"uniform {float(condition.total_pressure or 0.0) / rho}")
        return Dict((Entry("type", Word("totalPressure")), Entry("p0", p0), Entry("value", p0)))
    if kind == "pressure_outlet":
        if condition.pressure is None:
            raise CompileInvalid(f"the outlet {condition.name!r} has no pressure")
        if rho <= 0:
            raise CompileInvalid(f"rho must be positive to convert {condition.name!r}'s pressure")
        if condition.pressure_profile is not None:
            kinematic = condition.pressure_profile.affine(1.0 / rho)
            return uniform_fixed_value(function1(kinematic), f"uniform {start_value(kinematic)}")
        return Dict(
            (
                Entry("type", Word("fixedValue")),
                Entry("value", Raw(f"uniform {condition.pressure / rho}")),
            )
        )
    if kind in ("wall", "unassigned"):
        return Dict((Entry("type", Word("zeroGradient")),))
    if kind == "slip_wall":
        return Dict((Entry("type", Word("slip")),))
    if kind in CONSTRAINT_KINDS:
        return Dict((Entry("type", Word(condition.patch_type)),))
    raise CompileUnsupported(
        f"no pressure condition for patch kind {kind!r}",
        details={"code": "compile.unsupported", "kind": kind, "patch": condition.name},
    )


#: A `symmetry` condition may use OpenFOAM's planar `symmetryPlane` or non-planar `symmetry` mesh
#: patch. The field patch type must match the mesh patch type.
ALLOWED_PATCH_TYPES: dict[str, tuple[str, ...]] = {
    "velocity_inlet": ("patch",),
    "mass_flow_inlet": ("patch",),
    "volume_flow_inlet": ("patch",),
    "pressure_inlet": ("patch",),
    "pressure_outlet": ("patch",),
    "mass_flow_outlet": ("patch",),
    "device_intake": ("patch",),
    "device_exhaust": ("patch",),
    "wall": ("wall", "patch"),
    "slip_wall": ("wall", "patch"),
    "symmetry": (SYMMETRY_PATCH_TYPE, SYMMETRY_PATCH_TYPE_NONPLANAR),
    "cyclic": ("cyclic",),
    # The 2D front/back (ADR-0031): the kind IS the patch type, set by the solve snapshot.
    "empty": ("empty",),
    "wedge": ("wedge",),
    # A default patch the mesher made and nobody assigned a condition to.
    # `noSlip`/`zeroGradient` is what
    # OpenFOAM's own tutorials use for one, and a patch with NO entry is a FOAM FATAL at start.
    "unassigned": ("patch", "wall"),
}


def _validate_flow_conditions(condition: PatchCondition) -> None:
    """The values of ADR-0022's 2026-12-15 conditions: finite, and above zero where they must be."""

    def refuse(what: str) -> CompileInvalid:
        return CompileInvalid(
            f"the {condition.kind.replace('_', ' ')} {condition.name!r} needs {what}",
            details={"code": "compile.invalid", "patch": condition.name},
        )

    def finite(*values: float) -> bool:
        return all(math.isfinite(value) for value in values)

    if condition.kind == "pressure_inlet" and (
        condition.total_pressure is None or not finite(condition.total_pressure)
    ):
        raise refuse("a total pressure")
    if condition.kind == "mass_flow_outlet" and not (
        condition.mass_flow is not None and 0 < condition.mass_flow < float("inf")
    ):
        raise refuse("a mass flow above zero")
    if condition.wall_velocity is not None and not finite(*condition.wall_velocity):
        raise refuse("a finite wall velocity")
    if condition.rotation_speed is not None and not (
        finite(condition.rotation_speed, *(condition.rotation_origin or ()))
        and math.hypot(*(condition.rotation_axis or (0.0, 0.0, 1.0))) > 0.0
    ):
        raise refuse("a finite speed, a point on the axis and an axis direction")
    if condition.roughness_height is not None and not (
        0 < condition.roughness_height < float("inf") and (condition.roughness_constant or 0.5) > 0
    ):
        raise refuse("a roughness height and constant above zero")


def validate_openings(patches: Sequence[PatchCondition]) -> None:
    """What the patches must hold together: an outlet that takes a given flow needs another
    opening that fixes the pressure, and a developed inlet a wall to develop from."""
    given = [p.name for p in patches if p.kind == "mass_flow_outlet"]
    if given and not any(p.kind in ("pressure_outlet", "pressure_inlet") for p in patches):
        raise CompileInvalid(
            f"{', '.join(given)} takes a given flow, so another opening must fix the pressure and "
            "take the rest: make one of the outlets a pressure outlet",
            details={"code": "compile.invalid", "patches": given},
        )
    shaped = [p.name for p in patches if p.inlet_profile is not None]
    if shaped and not any(p.patch_type == "wall" for p in patches):
        raise CompileInvalid(
            f"the developed profile of {', '.join(shaped)} is measured from the walls, and the "
            "case has none: use a uniform inlet",
            details={"code": "compile.invalid", "patches": shaped},
        )


def closed(patches: Sequence[PatchCondition]) -> bool:
    """Whether no opening fixes the pressure: its level is then pinned at one cell."""
    return not any(p.kind in ("pressure_outlet", "pressure_inlet") for p in patches)


def validate_patch(condition: PatchCondition, rho: float) -> None:
    """Refuse a patch whose kind cannot be expressed, or whose patch type contradicts its kind."""
    if condition.kind not in ALLOWED_PATCH_TYPES:
        raise CompileUnsupported(
            f"patch {condition.name!r} has kind {condition.kind!r}, "
            "which this writer cannot express",
            details={"code": "compile.unsupported", "kind": condition.kind},
        )
    allowed = ALLOWED_PATCH_TYPES[condition.kind]
    if condition.patch_type not in allowed:
        raise CompileInvalid(
            f"patch {condition.name!r} is a {condition.patch_type!r} in the mesh, so a "
            f"{condition.kind!r} condition does not belong on it (expected {', '.join(allowed)})",
            details={
                "code": "compile.invalid",
                "patch": condition.name,
                "patch_type": condition.patch_type,
                "kind": condition.kind,
            },
        )
    if condition.kind == "velocity_inlet" and condition.velocity is None:
        raise CompileInvalid(
            f"the velocity inlet {condition.name!r} has no velocity vector",
            details={"code": "compile.invalid", "patch": condition.name},
        )
    if condition.kind == "mass_flow_inlet" and not (
        condition.mass_flow is not None and 0 < condition.mass_flow < float("inf")
    ):
        raise CompileInvalid(
            f"the mass-flow inlet {condition.name!r} needs a mass flow above zero",
            details={"code": "compile.invalid", "patch": condition.name},
        )
    if condition.kind in DEVICE_KINDS:
        _validate_device(condition)
    _validate_flow_conditions(condition)
    if condition.kind == "pressure_outlet":
        if condition.pressure is None:
            raise CompileInvalid(
                f"the pressure outlet {condition.name!r} has no pressure",
                details={"code": "compile.invalid", "patch": condition.name},
            )
        if rho <= 0:
            raise CompileInvalid(
                f"rho must be positive to convert {condition.name!r}'s pressure to p/rho",
                details={"code": "compile.invalid", "rho": rho},
            )
