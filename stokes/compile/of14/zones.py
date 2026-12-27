"""Body zones in an OpenFOAM 14 case (ADR-0057): `constant/fvModels` and `constant/MRFProperties`.

The keywords were read, not remembered, from the install's `etc/templates` and `etc/caseDicts` and
from OpenFOAM-14's own sources:

* **`heatSource`** (`src/fvModels/general/heatSource`; `nonConformalCHT/constant/heatSource*`):
  `Q` the total power in W, which it divides by its own cells' volume, or `q` in W/m3. So the power
  given is the power put in, whatever the mesh makes of the body's volume.
* **`porosityForce`** (`src/fvModels/general/porosityForce`; `caseDicts/fvModels/porosity`) with the
  `DarcyForchheimer` model: `S = -(mu d + rho |U| f / 2) U`, per direction of its Cartesian
  coordinate system. The coefficients are written flat in `porosityForce { }`, the one spelling
  OpenFOAM, coupledSimpleFoam and gpuSimpleFoam all read. **It needs a cell zone by name**
  (`porosityModel` looks the word up in the mesh, where `all` is not a zone), so a whole region's
  porosity is given one first, with `topoSet` (`whole_zone_case`).
* **`MRFProperties`** (`src/finiteVolume/cfdTools/general/MRF`; `inflowOutflowRotating`):
  `cellZone`, `origin`, `axis`, and `omega` in rad/s. The field U stays the velocity in the standing
  frame. **`MRFnoSlip`** is the wall that turns with the zone, at `omega x r`; it names its zone
  with `MRFZoneName`, which is required as soon as there are two. A wall in the zone that stands
  still keeps `noSlip`.

Pure functions of the snapshot, called by the writers; `validate` is called once for every engine
(`stokes.run.executors`).
"""

from __future__ import annotations

import math
from typing import Any

from stokes.compile.errors import CompileInvalid, CompileUnsupported
from stokes.compile.foam import WORD_RE, Dict, Entry, List_, Raw, Word, render_file
from stokes.compile.snapshot import PatchCondition, RegionCase, SolveSnapshot
from stokes.compile.zone_case import ALL, Vector, ZoneCase
from stokes.physics.zones.model import HEAT_EXCHANGER, HEAT_SOURCE, POROUS_ZONE, ROTATING_ZONE
from stokes.physics.zones.support import refusal

from . import sliding

#: The cell zone `topoSet` makes of a whole region for its porosity.
WHOLE_ZONE = "wholeRegion"


def validate(snap: SolveSnapshot) -> None:
    """Refuse a zone its engine does not honour, or whose numbers cannot be a case, by name."""
    several = bool(snap.regions)
    held: list[tuple[tuple[ZoneCase, ...], tuple[PatchCondition, ...], bool]] = (
        [
            (r.fluid.zones, r.fluid.patches, False) if r.fluid is not None else (r.zones, (), True)
            for r in snap.regions
        ]
        if several
        else [(snap.zones, snap.patches, False)]
    )
    for zones, patches, solid in held:
        for zone in zones:
            why = refusal(
                zone.kind, snap.engine, energy=snap.energy or several, several=several, solid=solid
            )
            if why is not None:
                raise CompileUnsupported(
                    f"the zone {zone.name!r}: {why}",
                    details={
                        "code": "compile.unsupported",
                        "engine": snap.engine,
                        "zone": zone.name,
                    },
                )
            _check(zone, patches)
    sliding.validate(snap)


def _check(zone: ZoneCase, patches: tuple[PatchCondition, ...]) -> None:
    def invalid(message: str) -> CompileInvalid:
        return CompileInvalid(
            f"the zone {zone.name!r} {message}",
            details={"code": "compile.invalid", "zone": zone.name},
        )

    for text in (zone.name, zone.cell_zone):
        if not WORD_RE.match(text or ""):
            raise invalid(f"has a name OpenFOAM cannot read: {text!r}")
    if zone.kind == HEAT_SOURCE:
        given = [v for v in (zone.power, zone.power_density) if v is not None]
        if len(given) != 1 or not math.isfinite(given[0]):
            raise invalid("needs one finite power or power density")
    elif zone.kind == POROUS_ZONE:
        values = (*(zone.darcy or ()), *(zone.forchheimer or ()))
        if len(values) != 6 or not all(math.isfinite(v) and v >= 0 for v in values):
            raise invalid("needs three Darcy and three Forchheimer coefficients, zero or more")
        if not any(values):
            raise invalid("has no resistance: give it a coefficient above zero")
        axes(zone)
    elif zone.kind == ROTATING_ZONE:
        if not zone.speed or not math.isfinite(zone.speed):
            raise invalid("needs a speed other than zero")
        if zone.axis is None or math.hypot(*zone.axis) < 1e-12 or zone.origin is None:
            raise invalid("needs an axis and a point on it")
        if not any(p.moves if zone.sliding else p.mrf_zone == zone.name for p in patches):
            raise invalid(
                "has no wall that turns: a rotating frame moves the flow through the walls inside "
                "it. Put the rotor's walls inside its body"
            )
    elif zone.kind == HEAT_EXCHANGER:
        numbers = (zone.conductance, zone.other_temperature)
        if not all(v is not None and math.isfinite(v) and v > 0 for v in numbers):
            raise invalid("needs a conductance and the other side's temperature, above zero")
    else:
        raise invalid(f"is of an unknown kind {zone.kind!r}")


def axes(zone: ZoneCase) -> tuple[Vector, Vector]:
    """The porous directions as two unit vectors at right angles: the first as given, the second
    without its part along the first."""
    one, two = zone.axis_1 or (0.0, 0.0, 0.0), zone.axis_2 or (0.0, 0.0, 0.0)
    first, second = math.hypot(*one), math.hypot(*two)
    if first > 1e-12 and second > 1e-12:
        a = [c / first for c in one]
        b = [c / second for c in two]
        along = sum(x * y for x, y in zip(a, b, strict=True))
        rest = [y - along * x for x, y in zip(a, b, strict=True)]
        length = math.hypot(*rest)
        if length > 1e-3:
            return _tidy(a), _tidy([c / length for c in rest])
    raise CompileInvalid(
        f"the zone {zone.name!r} needs two directions that are not along one line",
        details={"code": "compile.invalid", "zone": zone.name},
    )


def _tidy(values: Any) -> Vector:  # Any: three floats
    x, y, z = (float(f"{v:.12g}") + 0.0 for v in values)
    return (x, y, z)


def _vector(values: Vector) -> Raw:
    return Raw("(" + " ".join(f"{v:.12g}" for v in values) + ")")


def fv_models(zones: tuple[ZoneCase, ...]) -> tuple[Entry, ...]:
    """The zones' entries of `constant/fvModels`."""
    out: list[Entry] = []
    for zone in zones:
        if zone.kind == HEAT_SOURCE:
            strength = (
                Entry("Q", float(zone.power))
                if zone.power is not None
                else Entry("q", float(zone.power_density or 0.0))
            )
            body = Dict(
                (
                    Entry("type", Word("heatSource")),
                    Entry("cellZone", Word(zone.cell_zone)),
                    strength,
                )
            )
        elif zone.kind == POROUS_ZONE:
            body = _porosity(zone)
        elif zone.kind == HEAT_EXCHANGER:
            body = _exchanger(zone)
        else:
            continue
        out.append(Entry(f"zone_{zone.name}", body))
    return tuple(out)


def _exchanger(zone: ZoneCase) -> Dict:
    """`heatTransfer` (`src/fvModels/interRegion`): htc Av (Ta - T) in every cell, partly implicit
    so that a strong core cannot overshoot the other side. Only the product counts, so it is all in
    `htc`. The agent loads its library, as it does radiation's."""
    return Dict(
        (
            Entry("type", Word("heatTransfer")),
            Entry("cellZone", Word(zone.cell_zone)),
            Entry("semiImplicit", Word("yes")),
            Entry("Ta", float(zone.other_temperature or 0.0)),
            Entry("Av", 1.0),
            Entry("heatTransferCoefficientModel", Word("constant")),
            Entry("htc", float(zone.conductance or 0.0)),
        )
    )


def _porosity(zone: ZoneCase) -> Dict:
    first, second = axes(zone)
    cell_zone = WHOLE_ZONE if zone.cell_zone == ALL else zone.cell_zone
    return Dict(
        (
            Entry("type", Word("porosityForce")),
            Entry(
                "porosityForce",
                Dict(
                    (
                        Entry("type", Word("DarcyForchheimer")),
                        Entry("cellZone", Word(cell_zone)),
                        Entry("d", _vector(zone.darcy or (0.0, 0.0, 0.0))),
                        Entry("f", _vector(zone.forchheimer or (0.0, 0.0, 0.0))),
                        Entry(
                            "coordinateSystem",
                            Dict(
                                (
                                    Entry("type", Word("cartesian")),
                                    Entry("origin", Raw("(0 0 0)")),
                                    Entry(
                                        "coordinateRotation",
                                        Dict(
                                            (
                                                Entry("type", Word("axesRotation")),
                                                Entry("e1", _vector(first)),
                                                Entry("e2", _vector(second)),
                                            )
                                        ),
                                    ),
                                )
                            ),
                        ),
                    )
                ),
            ),
        )
    )


def files(snap: SolveSnapshot, own: tuple[Entry, ...] = ()) -> dict[str, str]:
    """What one fluid's zones add to its case: `fvModels` (after ``own``, the writer's own
    entries) and `MRFProperties`; each only with something in it."""
    out: dict[str, str] = {}
    models = (*own, *fv_models(snap.zones))
    if models:
        out["constant/fvModels"] = render_file("fvModels", Dict(models), location="constant")
    turning = [zone for zone in snap.zones if zone.kind == ROTATING_ZONE and not zone.sliding]
    if turning:
        out["constant/MRFProperties"] = render_file(
            "MRFProperties",
            Dict(
                tuple(
                    Entry(
                        zone.name,
                        Dict(
                            (
                                Entry("cellZone", Word(zone.cell_zone)),
                                Entry("origin", _vector(zone.origin or (0.0, 0.0, 0.0))),
                                Entry("axis", _vector(zone.axis or (0.0, 0.0, 1.0))),
                                Entry("omega", float(zone.speed or 0.0)),
                            )
                        ),
                    )
                    for zone in turning
                )
            ),
            location="constant",
        )
    return out


def solid_files(region: RegionCase) -> dict[str, str]:
    """A solid region's heat sources, in its own folder."""
    models = fv_models(region.zones)
    if not models:
        return {}
    text = render_file("fvModels", Dict(models), location="constant")
    return {f"constant/{region.name}/fvModels": text}


def turning_wall(zone: str) -> Dict:
    """The wall that turns with the rotating zone called ``zone``."""
    return Dict(
        (
            Entry("type", Word("MRFnoSlip")),
            Entry("MRFZoneName", Word(zone)),
            Entry("value", Raw("uniform (0 0 0)")),
        )
    )


def whole_zone_case(
    snap: SolveSnapshot, case: tuple[dict[str, str], list[dict[str, Any]]]
) -> tuple[dict[str, str], list[dict[str, Any]]]:
    """``case`` with the `topoSet` that names every cell of a region whose whole body is porous.

    One `topoSetDict` per region that needs it, run before anything else (so before a
    decomposition, which carries the zone to every rank).
    """
    written, steps = case
    wanted: list[str] = []
    fluids = [(r.name, r.fluid) for r in snap.regions] if snap.regions else [("", snap)]
    for name, fluid in fluids:
        if fluid is not None and any(
            z.kind == POROUS_ZONE and z.cell_zone == ALL for z in fluid.zones
        ):
            wanted.append(name)
    if not wanted:
        return case
    action = Dict(
        (
            Entry("name", Word(WHOLE_ZONE)),
            Entry("type", Word("cellZoneSet")),
            Entry("action", Word("new")),
            Entry("source", Word("boxToCell")),
            Entry("box", Raw("(-1e+15 -1e+15 -1e+15) (1e+15 1e+15 1e+15)")),
        )
    )
    text = render_file(
        "topoSetDict", Dict((Entry("actions", List_((action,))),)), location="system"
    )
    first: list[dict[str, Any]] = []
    files_out = dict(written)
    for name in wanted:
        files_out[f"system/{name}/topoSetDict" if name else "system/topoSetDict"] = text
        first.append(
            {
                "name": f"wholeRegion_{name}" if name else "wholeRegion",
                "argv": ["topoSet", *(("-region", name) if name else ())],
                "timeout_s": 600,
            }
        )
    return files_out, [*first, *steps]
