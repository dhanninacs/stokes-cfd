"""Thermal radiation's part of the solve snapshot (ADR-0058).

Reads the settings' radiation group, each boundary's emissivity and radiation temperature, and the
regions' own values, and adds them to a finished snapshot: `with_radiation` for one region,
`with_radiation_regions` for several. Without radiation both give back what they were given, so
every other case and its basis are untouched.

## The wall's under-relaxation, and why it is worked out here

A wall that is not held at a temperature takes the one at which conduction into its cell balances
the radiation it absorbs less what it emits. OpenFOAM puts the radiation in explicitly: the
temperature of one pass sets the emission of the next. The passes are a fixed-point iteration whose
gain is `G = 4 e sigma T^3 delta / k` (`radiation_numbers.wall_gain`), and it diverges once the
relaxed step passes about `2 / (1 + G)`. In still air beside a 25 mm half-cell at 600 K, G is 47:
relaxed by 0.1 the run was infinite at the ninth iteration (measured, 2026-12-15).

`1 / (1 + G)` is also the step that lands on the answer in one pass, so a wall is relaxed by
`SAFETY / (1 + G)`, with G at the hottest temperature the set-up can reach and the conductivity
of the still fluid. The same cavity then converged at 600 K and 1000 K, in the same iterations
whatever the safety between 1 and 0.1. A turbulent wall conducts better than the still fluid, so it
only settles more slowly. The converged answer does not depend on the value.

Import rule: the standard library, the snapshot records and the physics formulas.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from stokes.compile.of14 import radiation as writer
from stokes.compile.snapshot import PatchCondition, RadiationCase, RegionCase, SolveSnapshot
from stokes.physics.radiation_numbers import radiative_wall_temperature, wall_gain
from stokes.run.errors import SolveInvalid
from stokes.run.thermal import number

if TYPE_CHECKING:  # pragma: no cover - typing only
    from stokes.model import Project
    from stokes.model.nodes import Node

#: The part of the one-pass step a wall takes; below 1 for the lag between a wall's temperature
#: and the radiation that answers it.
SAFETY = 0.3
#: m: the wall cell taken when the mesh settings give no size (an imported mesh). Large, which
#: only makes the walls settle more slowly.
UNKNOWN_CELL = 0.05
#: The openings whose radiation temperature is read.
OPENING_KINDS: tuple[str, ...] = (
    "velocity_inlet",
    "mass_flow_inlet",
    "volume_flow_inlet",
    "pressure_inlet",
    "pressure_outlet",
    "mass_flow_outlet",
)


def radiation_case(params: Any, energy: bool = True) -> RadiationCase | None:  # Any: node params
    """The settings' radiation, or None when it is off. Refuses an engine that has none."""
    model = str(params.get("radiation") or "none")
    if model == "none":
        return None
    refuse_engine(str(params.get("engine") or "of14.incompressibleFluid"))
    if not energy:
        raise SolveInvalid(
            "radiation carries heat, so it needs the energy equation: turn energy on, or set "
            "Radiation to none",
            code="solve.radiation_engine",
        )
    return RadiationCase(
        model=model,
        interval=int(params.get("radiation_interval") or 1),
        absorption=number(params.get("absorption_coefficient")),
        azimuthal=int(params.get("radiation_azimuthal") or 3),
        polar=int(params.get("radiation_polar") or 6),
        emissivity=float(params.get("wall_emissivity") or 0.9),
    )


def problem(params: Any) -> str:  # Any: node params
    """Why the settings' radiation cannot run, before there is a mesh; empty when it can."""
    from stokes.errors import StokesError

    try:
        case = radiation_case(params, bool(params.get("energy")))
        if case is not None:
            writer.validate_case(case)
    except StokesError as exc:
        return str(exc)
    return ""


def settle_engine(wanted: dict[str, Any], current: Any) -> None:  # Any: node params
    """`solve.configure`'s rule: an engine that has no radiation, or the energy equation turned
    off, turns it off as well, as it does the density model; asked for there, it is refused."""
    engine = str(wanted.get("engine", current.get("engine") or "of14.incompressibleFluid"))
    energy = bool(wanted.get("energy", current.get("energy")))
    chosen = str(wanted.get("radiation", current.get("radiation")) or "none")
    if chosen == "none" or (engine in writer.ENGINES and energy):
        return
    if "radiation" in wanted:
        radiation_case({**dict(current), **wanted}, energy)
    wanted["radiation"] = "none"


def refuse_engine(engine: str) -> None:
    """Refuse radiation on an engine that does not solve it, naming the engine."""
    if engine not in writer.ENGINES:
        raise SolveInvalid(
            f"the engine {engine} does not solve radiation: use of14.fluid, or set Radiation to "
            "none",
            code="solve.radiation_engine",
            details={"engine": engine},
        )


def with_radiation(project: Project, params: Any, snap: SolveSnapshot) -> SolveSnapshot:
    """``snap`` with its radiation, read from the settings and its boundaries."""
    case = radiation_case(params, snap.energy)
    if case is None:
        return snap
    boundaries = {node.name: node for node in project.root.walk() if node.type == "boundary"}
    patches = tuple(_own_values(p, boundaries.get(p.name)) for p in snap.patches)
    snap = replace(snap, radiation=case, patches=patches)
    return _relaxed(snap, _hottest([snap]), cell_size(project), _chosen(params))


def with_radiation_regions(
    project: Project, params: Any, regions: list[dict[str, Any]], cases: list[RegionCase]
) -> list[RegionCase]:
    """The regions of a multi-region case with theirs: each fluid's absorption or its absence, the
    emissivity of the solid on the other side of each shared wall, and which walls pass radiation
    on both sides."""
    shared = radiation_case(params)
    if shared is None:
        return cases
    nodes = _region_nodes(project, regions)
    boundaries = {node.name: node for node in project.root.walk() if node.type == "boundary"}

    def own(name: str, param: str) -> float | None:
        """A region's own value, or None where it is empty or zero: the settings' then holds."""
        node = nodes.get(name)
        return (number(node.params.get(param)) or None) if node is not None else None

    def radiates(case: RegionCase) -> bool:
        node = nodes.get(case.name)
        return case.fluid is not None and (node is None or node.params.get("radiates") is not False)

    held = {str(r.get("name")): {str(p) for p in r.get("patches") or ()} for r in regions}
    beside = {case.name: case for case in cases}
    hottest = _hottest([c.fluid for c in cases if c.fluid is not None])
    out: list[RegionCase] = []
    for case in cases:
        if case.fluid is None:
            out.append(case)
            continue
        if not radiates(case):
            out.append(replace(case, fluid=replace(case.fluid, radiation=None)))
            continue
        absorption = own(case.name, "absorption_coefficient")
        patches = []
        conductances: dict[str, float] = {}
        for patch in case.fluid.patches:
            if patch.thermal != "coupled":
                patches.append(_own_values(patch, boundaries.get(patch.name)))
                continue
            other = beside[patch.name.removeprefix(f"{case.name}_to_")]
            conductances[patch.name] = other.kappa if other.fluid is None else other.fluid.kappa
            patches.append(
                replace(
                    patch,
                    emissivity=own(other.name, "emissivity"),
                    neighbour_radiates=True if radiates(other) else None,
                )
            )
        fluid = replace(
            case.fluid,
            radiation=replace(
                shared,
                absorption=shared.absorption if absorption is None else absorption,
                measured=tuple(
                    p.name
                    for p in patches
                    if p.thermal == "coupled" or p.name in held.get(case.name, ())
                ),
            ),
            patches=tuple(patches),
        )
        fluid = _relaxed(fluid, hottest, cell_size(project), _chosen(params), conductances)
        out.append(replace(case, fluid=fluid))
    if not any(c.fluid is not None and c.fluid.radiation is not None for c in out):
        raise SolveInvalid(
            "radiation is on, but every fluid region is left out of it: let one take part, or set "
            "Radiation to none",
            code="solve.radiation_nowhere",
        )
    return _left_out(out)


def _left_out(cases: list[RegionCase]) -> list[RegionCase]:
    """A fluid left out of the radiation still reads the flux at a wall it shares with one that
    takes part, with that wall's relaxation."""
    radiating = {
        patch.name: patch
        for case in cases
        if case.fluid is not None and case.fluid.radiation is not None
        for patch in case.fluid.patches
        if patch.thermal == "coupled"
    }

    def told(case: RegionCase, patch: PatchCondition) -> PatchCondition:
        other = patch.name.removeprefix(f"{case.name}_to_")
        across = radiating.get(f"{other}_to_{case.name}") if patch.thermal == "coupled" else None
        if across is None:
            return patch
        relaxation = across.radiation_relaxation
        return replace(patch, neighbour_radiates=True, radiation_relaxation=relaxation)

    return [
        case
        if case.fluid is None or case.fluid.radiation is not None
        else replace(
            case,
            fluid=replace(case.fluid, patches=tuple(told(case, p) for p in case.fluid.patches)),
        )
        for case in cases
    ]


def _region_nodes(project: Project, regions: list[dict[str, Any]]) -> dict[str, Node]:
    """The region node of each mesh region, by the mesh's name for it."""
    from stokes.run.snapshot import _material_of

    found = ((str(r.get("name")), _material_of(project, str(r.get("part")))) for r in regions)
    return {name: node for name, node in found if node is not None}


def _own_values(patch: PatchCondition, boundary: Node | None) -> PatchCondition:
    """A patch with its boundary's emissivity (a wall) or radiation temperature (an opening)."""
    if boundary is None:
        return patch
    if patch.kind in writer.WALL_KINDS:
        value = boundary.params.get("emissivity")
        return patch if value is None else replace(patch, emissivity=float(value))
    at = number(boundary.params.get("radiation_temperature"))
    if patch.kind not in OPENING_KINDS or at == 0.0:  # zero: the gas's own
        return patch
    return replace(patch, radiation_temperature=at)


def _hottest(fluids: Iterable[SolveSnapshot]) -> float:
    """K: the highest temperature anything in the case is given or starts at."""
    found = []
    for snap in fluids:
        found.append(snap.T_ref)
        if snap.initial is not None and snap.initial.temperature is not None:
            found.append(snap.initial.temperature)
        for patch in snap.patches:
            held = (patch.temperature, patch.ambient_temperature, patch.radiation_temperature)
            found += [value for value in held if value is not None]
    return max(found)


def cell_size(project: Project) -> float:
    """m: the mesh's base size, which no wall cell is larger than."""
    settings = project.find("/mesh/settings")
    size = 0.0 if settings is None else number(settings.params.get("base_size"))
    return size if size > 0.0 else UNKNOWN_CELL


def _chosen(params: Any) -> float | None:
    value = params.get("relax_radiation")
    return None if value is None else float(value)


def _relaxed(
    snap: SolveSnapshot,
    hottest: float,
    cell: float,
    chosen: float | None,
    beside: dict[str, float] | None = None,
) -> SolveSnapshot:
    """``snap`` with each free wall's under-relaxation (the module docstring); ``beside`` is the
    conductivity on the other side of a conjugate wall, by patch."""
    case = snap.radiation
    if case is None:
        return snap
    free = ("zeroGradient", "heatFlux", "convection", "coupled")
    patches = []
    for patch in snap.patches:
        if patch.kind not in writer.WALL_KINDS or patch.thermal not in free:
            patches.append(patch)
            continue
        emissivity = case.emissivity if patch.emissivity is None else patch.emissivity
        at = radiative_wall_temperature(hottest, patch.heat_flux or 0.0, emissivity)
        conductivity = snap.kappa + (beside or {}).get(patch.name, 0.0)
        gain = wall_gain(emissivity, at, 2.0 * conductivity / cell)
        own = SAFETY / ((1.0 + gain) * case.interval)
        patches.append(
            replace(patch, radiation_relaxation=float(f"{own:.3g}") if chosen is None else chosen)
        )
    return replace(snap, patches=tuple(patches))
