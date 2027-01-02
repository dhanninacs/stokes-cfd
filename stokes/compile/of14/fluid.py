"""Pure Foundation 14 single-fluid case writer with explicit thermodynamics.

Constant-density energy cases retain the validated buoyant p_rgh formulation (ADR-0027).
Ideal gases use absolute pressure and sensible enthalpy, with zero gravity. Shared momentum
transport supplies all supported RAS and LES models. Time controls distinguish steady
iterations from physical transient seconds. The module retains the existing thermal boundary
and hydrostatic initialisation machinery, hence its size beyond the usual 500-line guideline.
"""

from __future__ import annotations

import math
from typing import Any

from stokes.compile import monitors as user_monitors
from stokes.compile.errors import CompileInvalid, CompileUnsupported
from stokes.compile.foam import (
    WORD_RE,
    Dict,
    Entry,
    FuncInclude,
    Raw,
    Tuple_,
    Word,
    render_file,
)
from stokes.compile.parallel import (
    decompose_par_dict,
    decompose_step,
    reconstruct_fields_step,
    written_times,
)
from stokes.compile.snapshot import (
    CONSTRAINT_KINDS,
    THERMAL_KINDS,
    PatchCondition,
    SolveSnapshot,
    convected_gradient,
    gradient_schemes,
    laplacian_scheme,
    sn_grad_scheme,
)

from . import (
    fluid_thermo,
    gpu_fluid,
    gpu_species,
    radiation,
    start_up,
    start_velocity,
    turbulence,
)
from . import pressure as gpu_pressure
from . import species as species_writer
from . import zones as zone_writer
from .boundaries import closed, validate_openings, validate_patch, velocity_field
from .control import average_function, purge_write, stop_function, transient_write
from .time_functions import function1, start_value, uniform_fixed_value
from .tolerance import linear_tolerance, pressure_tolerance

#: Changes in thermodynamics, time controls and model fields invalidate earlier generated cases.
#: 7: second-order energy convection (linearUpwind). 8: closed natural convection, relaxed anew.
WRITER_VERSION = "of14-fluid/8"

#: The one engine this writer expresses (ADR-0027 decision 1), and the species engine whose gas
#: path it shares (ADR-0052): `species_writer` adds the mixture, chemistry and species fields.
ENGINE = "of14.fluid"
#: `gpu.fluid` (ADR-0062 M4) is a closed Boussinesq case of this writer run by gpuFluidFoam on the
#: GPU: `gpu_fluid` has what it refuses and where its case differs. `gpu.species` (ADR-0062 M4b) is
#: the species engine's inert case run by gpuSpeciesFoam: `gpu_species` has the same.
ENGINES = (ENGINE, species_writer.ENGINE, gpu_fluid.ENGINE, gpu_species.ENGINE)
#: The engines that take a species block.
SPECIES_ENGINES = (species_writer.ENGINE, gpu_species.ENGINE)

_SOLVER = "fluid"
_FLOW_RATE_FUNC = "patchFlowRate"
_PATCH_AVERAGE_FUNC = "patchAverage"

_DIMS_VELOCITY = Raw("[0 1 -1 0 0 0 0]")
_DIMS_PRESSURE = Raw("[1 -1 -2 0 0 0 0]")
_DIMS_TEMPERATURE = Raw("[0 0 0 1 0 0 0]")
_DIMS_ACCELERATION = Raw("[0 1 -2 0 0 0 0]")


def write(snap: SolveSnapshot, heat_target: float | None = None) -> dict[str, str]:
    """The case files, with the thermodynamic formulation and turbulence fields it needs.

    ``heat_target`` is the energy's own residual target, for a flow that waits for its solids.

    Raises `CompileUnsupported` for unsupported physics and `CompileInvalid` for invalid values.
    """
    _validate(snap)
    written: dict[str, str] = {
        "system/controlDict": render_file("controlDict", _control_dict(snap), location="system"),
        "system/fvSchemes": render_file("fvSchemes", _fv_schemes(snap), location="system"),
        "system/fvSolution": render_file(
            "fvSolution", _fv_solution(snap, heat_target), location="system"
        ),
        "constant/physicalProperties": render_file(
            "physicalProperties", _physical_properties(snap), location="constant"
        ),
        "constant/momentumTransport": render_file(
            "momentumTransport", turbulence.momentum_transport(snap), location="constant"
        ),
        "constant/g": render_file(
            "g", _gravity(snap), cls="uniformDimensionedVectorField", location="constant"
        ),
        "constant/pRef": render_file(
            "pRef", _p_ref(snap), cls="uniformDimensionedScalarField", location="constant"
        ),
        "0/U": render_file("U", _velocity(snap), cls="volVectorField", location="0"),
        "0/p": render_file("p", _pressure(snap), cls="volScalarField", location="0"),
        "0/p_rgh": render_file("p_rgh", _p_rgh(snap), cls="volScalarField", location="0"),
        "0/T": render_file("T", _temperature(snap), cls="volScalarField", location="0"),
        "system/fvConstraints": render_file(
            "fvConstraints", _fv_constraints(snap), location="system"
        ),
    }
    if gpu_fluid.on_gpu_fluid(snap) or gpu_species.on_gpu_species(snap):
        # gpuFluidFoam and gpuSpeciesFoam refuse the file, and with it the temperature limit.
        del written["system/fvConstraints"]
    if fluid_thermo.is_gas(snap):
        # The presence of p_rgh selects the buoyant formulation in the external solver.
        for name in ("0/p_rgh", "constant/g", "constant/pRef"):
            del written[name]
    if _hydrostatic(snap):
        written["0/ph_rgh"] = render_file(
            "ph_rgh", _p_rgh(snap, hydrostatic=True), cls="volScalarField", location="0"
        )
    written.update(zone_writer.files(snap, (*_device_heat(snap), *radiation.models(snap))))
    written.update(turbulence.field_files(snap))
    written.update(radiation.files(snap))
    if snap.species is not None:
        written.update(_species_files(snap))
    if snap.cores > 1:
        written["system/decomposeParDict"] = decompose_par_dict(snap.cores)
    if start_up.asked(snap):
        thick = start_up.thicker(snap)
        written["system/controlDict" + start_up.ENDING] = render_file(
            "controlDict", _control_dict(thick, monitored=False), location="system"
        )
        written["constant/physicalProperties" + start_up.ENDING] = render_file(
            "physicalProperties", _physical_properties(thick), location="constant"
        )
    return written


def _species_files(snap: SolveSnapshot) -> dict[str, str]:
    """The species engine's files (ADR-0052): the mechanism, the mixture, chemistry and Y."""
    case = species_writer.validate(snap)
    files = species_writer.chemkin_files(case)
    files["constant/physicalProperties"] = render_file(
        "physicalProperties", species_writer.physical_properties(case), location="constant"
    )
    files["constant/chemistryProperties"] = render_file(
        "chemistryProperties", species_writer.chemistry_properties(case), location="constant"
    )
    files["constant/reactionProperties"] = render_file(
        "reactionProperties", species_writer.reaction_properties(case), location="constant"
    )
    for name in (None, *species_writer.field_species(snap, case)):
        parts = species_writer.species_field(snap, name, case)
        files[f"0/{name or 'Ydefault'}"] = render_file(
            name or "Ydefault",
            _volume_field(Raw("[0 0 0 0 0 0 0]"), parts["internal"], parts["boundary"]),
            cls="volScalarField",
            location="0",
        )
    return files


def solver_name(snap: SolveSnapshot) -> str:
    """The `foamRun -solver` this snapshot runs: `multicomponentFluid` with species."""
    return species_writer.SOLVER if snap.species is not None else _SOLVER


def steps(snap: SolveSnapshot) -> list[dict[str, Any]]:
    """The job steps that run this case: `foamRun -solver fluid`, decomposed above one rank.

    The shape matches the incompressible writer's so the executor can dispatch on the engine
    alone. The `foamRun` parser reads the energy residual as `e` or `h`, and the
    agent's flag list accepts `-solver fluid`.
    """
    _validate(snap)
    run: list[dict[str, Any]] = []
    if snap.species is not None:
        run.append(species_writer.chemkin_step())
    if start_up.asked(snap):
        run += start_up.steps(solver_name(snap))
    if snap.cores > 1:
        run.append(decompose_step())
    end = snap.end_time if snap.transient else snap.iterations
    parse_params: dict[str, Any] = {"end_time": end}
    if snap.species is not None:
        # One folded residual series for every species (ADR-0052 decision 7).
        parse_params["species"] = list(snap.species.species)
    run.append(
        {
            "name": "solve",
            # gpuFluidFoam reads the solver from controlDict, as foamRun does, and prints
            # foamRun's residual lines (ADR-0062 M4).
            "argv": [gpu_fluid.APPLICATION]
            if gpu_fluid.on_gpu_fluid(snap)
            else [gpu_species.APPLICATION]
            if gpu_species.on_gpu_species(snap)
            else ["foamRun", "-solver", solver_name(snap)],
            **({"ranks": snap.cores} if snap.cores > 1 else {}),
            "timeout_s": 7200 if snap.species is None else 86400,
            "parse": "foamRun",
            "parse_params": parse_params,
        }
    )
    if snap.cores > 1:
        run.append(
            reconstruct_fields_step(
                written_times(
                    transient=snap.transient,
                    end_time=snap.end_time,
                    write_time=snap.write_time,
                    delta_t=snap.delta_t,
                    write_interval=snap.write_interval,
                )
            )
        )
    return run


def basis(snap: SolveSnapshot) -> str:
    """This writer's part of the run basis, as `stokes.compile.of14.basis` is for its engine."""
    species = f":{species_writer.WRITER_VERSION}" if snap.species is not None else ""
    rays = f":{radiation.WRITER_VERSION}" if snap.radiation is not None else ""
    # A Boussinesq fluid's specific heat was corrected (2026-12-15): its earlier runs are stale.
    law = ":cv2" if snap.density_model == "boussinesq" else ""
    return f"{WRITER_VERSION}:{snap.engine}:{snap.turbulence}{species}{law}{rays}"


# ---------------------------------------------------------------------- validation


def _validate(snap: SolveSnapshot) -> None:
    """Everything this case cannot be, checked before a single file is printed."""
    if snap.engine not in ENGINES:
        raise CompileUnsupported(
            f"engine {snap.engine!r} is not written by the fluid writer; it writes "
            f"{', '.join(ENGINES)}",
            details={"code": "compile.unsupported", "engine": snap.engine},
        )
    if (snap.engine in SPECIES_ENGINES) != (snap.species is not None):
        raise CompileInvalid(
            f"{' and '.join(SPECIES_ENGINES)} need a species block, and only they take one",
            details={"code": "compile.invalid", "engine": snap.engine},
        )
    if not snap.energy:
        raise CompileUnsupported(
            f"{ENGINE} always solves the energy equation; turn energy on or use "
            "of14.incompressibleFluid",
            details={"code": "compile.unsupported", "energy": False},
        )
    _validate_numbers(snap)
    if gpu_fluid.on_gpu_fluid(snap):
        gpu_fluid.validate(snap)
    if gpu_species.on_gpu_species(snap):
        gpu_species.validate(snap)
    gpu_pressure.validate(snap)
    fluid_thermo.validate(snap)
    turbulence.validate(snap)
    radiation.validate(snap)
    if not snap.patches:
        raise CompileInvalid("a case needs at least one patch", details={"code": "compile.invalid"})
    seen: set[str] = set()
    for condition in snap.patches:
        if condition.name in seen:
            raise CompileInvalid(
                f"two patches are called {condition.name!r}",
                details={"code": "compile.invalid", "patch": condition.name},
            )
        seen.add(condition.name)
        _word_or_refuse(condition.name, "patch name")
        _word_or_refuse(condition.patch_type, "patch type")
        validate_patch(condition, snap.rho)
        physical: tuple[float, ...] = condition.velocity or ()
        if condition.pressure is not None:
            physical += (condition.pressure,)
        if condition.centroid is not None:
            physical += condition.centroid
        if not all(math.isfinite(value) for value in physical):
            raise CompileInvalid(f"patch {condition.name!r} has non-finite physical values")
        _validate_thermal(condition)
        if (
            _has_gravity(snap)
            and condition.kind in ("pressure_outlet", "pressure_inlet")
            and not condition.centroid
        ):
            raise CompileInvalid(
                f"the {condition.kind.replace('_', ' ')} {condition.name!r} has no position; with "
                "gravity on, its "
                "p_rgh value depends on its height",
                details={"code": "compile.invalid", "patch": condition.name},
            )
    validate_openings(snap.patches)
    start_up.validate(snap)
    if snap.initial is not None and snap.initial.potential:
        # potentialFoam writes a volume flux, and this solver reads a mass flux of the same name.
        raise CompileUnsupported(
            f"{snap.engine} does not start from potential flow; start from the inlets, from values "
            "or at rest, or use of14.incompressibleFluid",
            details={"code": "compile.unsupported", "engine": snap.engine, "initial": "potential"},
        )
    for name in snap.monitor_patches:
        if name not in seen:
            raise CompileInvalid(
                f"monitor patch {name!r} is not one of the case's patches",
                details={"code": "compile.invalid", "patch": name},
            )


def _validate_numbers(snap: SolveSnapshot) -> None:
    """Counts, the residual target and the material: each must be a usable positive number."""
    if (
        isinstance(snap.cores, bool)
        or not isinstance(snap.cores, int)
        or not 1 <= snap.cores <= 256
    ):
        raise CompileInvalid(
            f"cores must be an integer from 1 to 256; got {snap.cores!r}",
            details={"code": "compile.invalid", "cores": snap.cores},
        )
    for name in ("iterations", "write_interval"):
        if getattr(snap, name) < 1:
            raise CompileInvalid(
                f"{name} must be at least 1; got {getattr(snap, name)}",
                details={"code": "compile.invalid", name: getattr(snap, name)},
            )
    positive: tuple[str, ...] = ("residual_target", "rho", "mu", "cp", "kappa", "T_ref", "p_ref")
    if snap.transient:
        positive += ("delta_t", "end_time")
    for name in positive:
        if not math.isfinite(getattr(snap, name)) or not getattr(snap, name) > 0:
            raise CompileInvalid(
                f"{name} must be positive for the energy equation; got {getattr(snap, name)}",
                details={"code": "compile.invalid", name: getattr(snap, name)},
            )
    if not all(math.isfinite(value) for value in snap.gravity):
        raise CompileInvalid("gravity components must be finite")


def _validate_thermal(condition: PatchCondition) -> None:
    """A patch's temperature condition: a kind this writer has, with the value that kind needs."""
    thermal = condition.thermal
    if thermal is None:
        if condition.kind in CONSTRAINT_KINDS:
            return
        raise CompileInvalid(
            f"patch {condition.name!r} has no temperature condition",
            details={"code": "compile.invalid", "patch": condition.name},
        )
    if thermal not in THERMAL_KINDS:
        # Refused, not written as adiabatic (ADR-0027).
        raise CompileUnsupported(
            f"patch {condition.name!r} has temperature condition {thermal!r}, which the fluid "
            f"writer cannot express; known: {', '.join(THERMAL_KINDS)}",
            details={"code": "compile.unsupported", "patch": condition.name, "thermal": thermal},
        )
    if thermal in ("fixedValue", "inletOutlet") and (
        not math.isfinite(condition.temperature or 0.0) or not (condition.temperature or 0.0) > 0
    ):
        raise CompileInvalid(
            f"patch {condition.name!r} needs a temperature above 0 K; got {condition.temperature}",
            details={"code": "compile.invalid", "patch": condition.name},
        )
    if thermal == "convection":
        h, ambient = condition.heat_transfer_coefficient, condition.ambient_temperature
        if not (h is not None and 0 < h < math.inf and ambient is not None and ambient > 0):
            raise CompileInvalid(
                f"the convection wall {condition.name!r} needs a heat transfer coefficient and an "
                "ambient temperature above zero",
                details={"code": "compile.invalid", "patch": condition.name},
            )
    if thermal == "deviceExhaust" and not condition.partner_patch:
        raise CompileInvalid(
            f"the device exhaust {condition.name!r} has no intake to take its air from",
            details={"code": "compile.invalid", "patch": condition.name},
        )
    if thermal == "heatFlux" and (
        condition.heat_flux is None or not math.isfinite(condition.heat_flux)
    ):
        raise CompileInvalid(
            f"the heat-flux wall {condition.name!r} needs a finite heat flux",
            details={"code": "compile.invalid", "patch": condition.name},
        )


def _has_gravity(snap: SolveSnapshot) -> bool:
    return any(float(component) != 0.0 for component in snap.gravity)


def _hydrostatic(snap: SolveSnapshot) -> bool:
    """Whether the case starts from a hydrostatic `p_rgh` (see the module docstring).

    Only with gravity, and only with a pressure outlet: with every patch `fixedFluxPressure`
    the `ph_rgh` equation has no level and the closed volume needs no column held up.
    """
    return (
        not fluid_thermo.is_gas(snap)
        and _has_gravity(snap)
        and any(c.kind in ("pressure_outlet", "pressure_inlet") for c in snap.patches)
    )


def _word_or_refuse(text: str, what: str) -> None:
    """Refuse a name a dictionary key cannot be, naming the value rather than a printed line."""
    if not WORD_RE.match(text or ""):
        raise CompileInvalid(
            f"the {what} {text!r} is not an OpenFOAM word",
            details={"code": "compile.invalid", "value": text},
        )


# ---------------------------------------------------------------------- system/


def _control_dict(snap: SolveSnapshot, *, monitored: bool = True) -> Dict:
    """Time and output controls; transient durations are physical seconds. ``monitored`` is off for
    the start-up's fluid, whose numbers are nobody's result."""
    watched = (
        *_monitors(snap),
        *user_monitors.functions(snap),
        *radiation.functions(snap),
        *average_function(snap, fluid_thermo.energy_field(snap)),
    )
    items: list[Any] = [
        Entry("solver", Word(solver_name(snap))),
        Entry("startFrom", Word("startTime")),
        Entry("startTime", 0),
        Entry("stopAt", Word("endTime")),
        Entry("endTime", snap.end_time if snap.transient else snap.iterations),
        Entry("deltaT", snap.delta_t if snap.transient else 1),
        # timeStep/write_interval, or physical write times and the adaptive step (`control.py`).
        *transient_write(snap),
        # A reacting run's adaptive step is capped as well (`species.REACTING_MAX_DELTA_T`).
        *species_writer.time_limit(snap),
        Entry("purgeWrite", purge_write(snap)),
        Entry("writeFormat", Word("ascii")),
        Entry("writePrecision", 8),
        Entry("writeCompression", Word("off")),
        Entry("timeFormat", Word("general")),
        Entry("timePrecision", 6),
        Entry("runTimeModifiable", False),
        # **Stop writes rather than kills** (`control.py`): always present, monitors or not.
        Entry(
            "functions",
            Dict((stop_function(), *(watched if monitored else ()))),
        ),
    ]
    return Dict(tuple(items))


def _monitors(snap: SolveSnapshot) -> tuple[Any, ...]:
    """Flow rate, area-averaged `p` and `T`, and the mass-flow-weighted `T` per monitor patch.
    `phi` is a mass flux here, so kg/s, and `T` weighted by it is the bulk temperature."""
    items: list[Any] = []
    for name in snap.monitor_patches:
        items.append(
            FuncInclude(f"{_FLOW_RATE_FUNC}(patch={name})", f"mass flow rate through {name}")
        )
        items.append(
            FuncInclude(
                f"{_PATCH_AVERAGE_FUNC}(patch={name}, fields=(p T))",
                f"area-averaged p and T on {name}",
            )
        )
        items.append(bulk_temperature_function(name))
    return tuple(items)


def bulk_temperature_name(patch: str) -> str:
    """The function (and `postProcessing` folder) name of a patch's bulk-temperature monitor."""
    return f"bulkT_{patch}"


def bulk_temperature_function(patch: str, region: str | None = None) -> FuncInclude:
    """`T` on ``patch`` averaged with the mass flux as the weight: the bulk (mixing-cup)
    temperature a duty is computed from.

    **Not the area average** (2026-11-24): on the mini plate exchanger the area-averaged outlet
    temperatures gave a duty of 51.4 W against 77.8 W from the flow-weighted ones (measured), and
    on its hot outlet the two read 341.93 K and 337.80 K. `operation` and `weightField` are
    `patchAverage`'s own entries, set through the call (measured on FoamWin 14 with
    `foamPostProcess`: the result matched an explicit `surfaceFieldValue` with
    `operation average; weightField phi;` to the last digit). **`funcName` names the folder**: the
    call text with every argument in it made a path over Windows' 260 characters in a deep job
    folder (measured, "Error 206" from `mkDir`).
    """
    tail = f", region={region}" if region else ""
    return FuncInclude(
        f"{_PATCH_AVERAGE_FUNC}(funcName={bulk_temperature_name(patch)}, patch={patch}, "
        f"fields=(T), operation=average, weightField=phi{tail})",
        f"mass-flow-weighted (bulk) T on {patch}",
    )


#: Fluent's own default temperature limits, K: far outside any real solution, so they never
#: change a converged answer; they stop an energy overshoot from becoming a fatal error.
T_LIMITS = (1.0, 5000.0)


#: Boussinesq only: the upper temperature limit keeps `beta (T - T0)` at or below this, so the
#: density never falls below half of `rho0`.
BOUSSINESQ_HEADROOM = 0.5


def temperature_limits(snap: SolveSnapshot) -> tuple[float, float]:
    """The `limitTemperature` bounds, K: `T_LIMITS`, with the top lowered for a Boussinesq fluid.

    **Measured on a 1 MW data hall (2026-12-13):** with `rho = rho0 (1 - beta (T - T0))` the
    density is negative above `T0 + 1/beta` (600 K for air at 300 K). In the first iterations
    the still air beside a 3.8 kW/m2 heat-flux wall overshot past that, the pressure equation's
    `rho/A` coefficients turned negative, and its first solve went to NaN (GAMG and PCG alike);
    the same case with constant density converged. Bounding T at `T0 + 0.5/beta` (450 K) kept the
    density positive and the case converged. A converged answer near the bound is outside the
    Boussinesq approximation anyway (`materials.boussinesq_range`).
    """
    low, high = T_LIMITS
    if snap.density_model == "boussinesq" and snap.thermal_expansion > 0:
        high = min(high, snap.T_ref + BOUSSINESQ_HEADROOM / snap.thermal_expansion)
    return low, high


def _fv_constraints(snap: SolveSnapshot) -> Dict:
    """`system/fvConstraints`: `limitTemperature` over the whole domain (`temperature_limits`).

    **Measured on the mixing elbow (2026-11-08):** k-omega SST on a polyhedral mesh and
    realizable k-epsilon on a tetrahedral one both stopped with "Negative initial temperature"
    (iterations 57 and 113): one cell's energy overshot below absolute zero during the first
    iterations, and the thermo's temperature inversion is fatal. The constraint bounds the energy
    after each solve so the run carries on and settles, which is what Fluent's limits do.
    """
    low, high = temperature_limits(snap)
    return Dict(
        (
            Entry(
                "limitT",
                Dict(
                    (
                        Entry("type", Word("limitTemperature")),
                        # OpenFOAM 14 selects with `cellZone all;` (`generatedCellZone`); the
                        # older `selectionMode all;` aborts with "cellZone not specified".
                        Entry("cellZone", Word("all")),
                        Entry("min", low),
                        Entry("max", high),
                    )
                ),
            ),
        )
    )


def _device_heat(snap: SolveSnapshot) -> tuple[Entry, ...]:
    """`constant/fvModels`: each device exhaust's heat; the body zones' own follow (`zones`).

    **A source, because no condition adds an offset.** OpenFOAM 14's `outletMappedUniformInlet`
    gives the exhaust its intake's mean temperature and nothing more, so the device's heat is a
    `heatSource` (total `Q`, W) over the cells beside the exhaust: an inline `patchCells` zone,
    which needs no `topoSet` step. The air is heated within one cell of leaving the device, and the
    energy balance is exact: what the device takes in at the intake comes back plus `Q`.
    """
    return tuple(
        Entry(
            f"{condition.name}_heat",
            Dict(
                (
                    Entry("type", Word("heatSource")),
                    Entry(
                        "cellZone",
                        Dict(
                            (
                                Entry("type", Word("patchCells")),
                                Entry("patch", Word(condition.name)),
                            )
                        ),
                    ),
                    Entry("Q", float(condition.heat or 0.0)),
                )
            ),
        )
        for condition in snap.patches
        if condition.kind == "device_exhaust" and (condition.heat or 0.0) > 0.0
    )


def _grad_schemes(snap: SolveSnapshot) -> tuple[Entry, ...]:
    """`Gauss linear`, with the velocity gradient cell-limited on a non-orthogonal mesh; others on
    tetrahedra (`gradient_schemes`)."""
    return tuple(Entry(name, Raw(scheme)) for name, scheme in gradient_schemes(snap, rebuilt=True))


def _non_orthogonal_correctors(snap: SolveSnapshot) -> int:
    """PIMPLE's non-orthogonal correctors: none on a mesh measured orthogonal (each one repeats
    every pressure solve), two above `NON_ORTHO_LIMIT`, one otherwise (and when unmeasured)."""
    if snap.non_orthogonal:
        return 2
    return 0 if snap.orthogonal else 1


def _pressure_driven(snap: SolveSnapshot) -> bool:
    """Whether a pressure inlet drives a steady run, which then takes SIMPLEC (`consistent yes`).

    **Measured on FoamWin 14 (2026-12-15):** the total pressure reads the speed of the iteration
    before, so the pressure and the speed must settle together. With SIMPLE's factors (pressure 0.3,
    equations 0.7) a 60 Pa duct diverged from every start tried; with SIMPLEC's (pressure
    unrelaxed, equations 0.9) it reached Bernoulli's speed to four digits, as the incompressible
    writer's SIMPLEC does.
    """
    return not snap.transient and any(c.kind == "pressure_inlet" for c in snap.patches)


def _relaxation(snap: SolveSnapshot) -> tuple[float, float]:
    """`(pressure, equations)` under-relaxation: tighter on a non-orthogonal mesh, SIMPLEC's for a
    pressure inlet."""
    if _pressure_driven(snap):
        return (1.0, 0.7 if snap.non_orthogonal else 0.9)
    return (0.2, 0.5) if snap.non_orthogonal else (0.3, 0.7)


def _energy_scheme(snap: SolveSnapshot, energy: str) -> str:
    """The energy convection scheme: second order, with upwind kept for a non-orthogonal mesh.

    **Measured (2026-11-23):** on a fixed-wall gyroid test section upwind gave h.a_v 10-20 %
    higher than `linearUpwind`, and a conjugate mini exchanger converged with `linearUpwind` on
    FoamWin 14. A mesh above the non-orthogonality bar keeps upwind: the elbow's 79.8-degree
    tetrahedral mesh has only been run with it, and nothing measured says linearUpwind holds there.
    """
    return "upwind" if snap.non_orthogonal else f"linearUpwind grad({energy})"


def _fv_schemes(snap: SolveSnapshot) -> Dict:
    """Energy-aware schemes with physical time derivatives for transient runs."""
    energy = fluid_thermo.energy_field(snap)
    convection = "Gauss" if snap.transient else "bounded Gauss"
    on_gpu = gpu_fluid.on_gpu_fluid(snap)
    momentum = gpu_fluid.MOMENTUM if on_gpu else f"linearUpwind {convected_gradient(snap)}"
    div_schemes = [
        Entry("default", Word("none")),
        Entry("div(phi,U)", Raw(f"{convection} {momentum}")),
        # multicomponentFluid convects the species and the enthalpy with one scheme, `Yi_h`:
        # bounded (limitedLinear 1) so a mass fraction stays in 0..1 (ADR-0052).
        Entry("div(phi,Yi_h)", Raw(f"{convection} limitedLinear 1"))
        if snap.species is not None
        else Entry(
            f"div(phi,{energy})",
            Raw(f"{convection} {gpu_fluid.CONVECTION if on_gpu else _energy_scheme(snap, energy)}"),
        ),
        # The kinetic energy in the energy equation: central differencing is what tipped the elbow's
        # tetrahedral mesh into a negative temperature, so a non-orthogonal mesh takes upwind.
        Entry("div(phi,K)", Raw(f"{convection} {'upwind' if snap.non_orthogonal else 'linear'}")),
    ]
    if energy == "e":
        # gpuFluidFoam reads the pressure work with central differencing only.
        work = "Gauss linear" if on_gpu else f"{convection} upwind"
        div_schemes.append(Entry("div(phi,(p|rho))", Raw(work)))
    div_schemes.append(Entry("div(((rho*nuEff)*dev2(T(grad(U)))))", Raw("Gauss linear")))
    base = Dict(
        (
            Entry(
                "ddtSchemes",
                Dict((Entry("default", Word("Euler" if snap.transient else "steadyState")),)),
            ),
            Entry("gradSchemes", Dict(_grad_schemes(snap))),
            Entry("divSchemes", Dict(tuple(div_schemes))),
            Entry("laplacianSchemes", Dict((Entry("default", Raw(laplacian_scheme(snap))),))),
            Entry("interpolationSchemes", Dict((Entry("default", Word("linear")),))),
            Entry("snGradSchemes", Dict((Entry("default", Raw(sn_grad_scheme(snap))),))),
        )
    )
    return radiation.augment_schemes(turbulence.augment_schemes(base, snap), snap)


def _fv_solution(snap: SolveSnapshot, heat_target: float | None = None) -> Dict:
    """PIMPLE controls with a separate final solve and no early stop for physical transients."""
    pressure = fluid_thermo.pressure_field(snap)
    energy = fluid_thermo.energy_field(snap)
    hydrostatic = _hydrostatic(snap)
    pressure_stop = pressure_tolerance(snap, 1e-07)
    transport_stop = 1e-07
    if not snap.transient:
        lowest = min(snap.residual_target, heat_target or snap.residual_target)
        transport_stop = linear_tolerance(lowest, 1e-07)

    def pressure_solver(final: bool = False) -> Dict:
        whole_gpu = gpu_fluid.on_gpu_fluid(snap) or gpu_species.on_gpu_species(snap)
        if gpu_pressure.on_gpu(snap) and not whole_gpu:
            return Dict(gpu_pressure.gpu_solver(snap, pressure_stop, 0 if final else 0.1))
        return Dict(
            (
                Entry("solver", Word("GAMG")),
                Entry("smoother", Word("GaussSeidel")),
                Entry("tolerance", pressure_stop),
                Entry("relTol", 0 if final else 0.1),
                # gpuFluidFoam (p_rgh) and gpuSpeciesFoam (p) solve with AmgX or their own
                # gpuAMG and do not read the solver's name (as gpuSimpleFoam, ADR-0054).
                *((gpu_fluid.gpu_amg(snap),) if whole_gpu else ()),
            )
        )

    def transport_solver(final: bool = False) -> Dict:
        return Dict(
            (
                Entry("solver", Word("smoothSolver")),
                Entry("smoother", Word("symGaussSeidel")),
                Entry("tolerance", transport_stop),
                Entry("relTol", 0 if final else 0.1),
            )
        )

    solvers = [
        Entry('"rho.*"', Dict((Entry("solver", Word("diagonal")),))),
        Entry(pressure, pressure_solver()),
    ]
    if hydrostatic:
        solvers.append(Entry("ph_rgh", pressure_solver()))
    transported = f"U|{energy}|Yi.*" if snap.species is not None else f"U|{energy}"
    solvers.append(Entry(f'"({transported})"', transport_solver()))
    if snap.transient:
        solvers.extend(
            (
                Entry(f"{pressure}Final", pressure_solver(final=True)),
                Entry(f'"({transported})Final"', transport_solver(final=True)),
            )
        )
    pimple = [
        Entry("momentumPredictor", Word("yes")),
        Entry("nNonOrthogonalCorrectors", _non_orthogonal_correctors(snap)),
    ]
    if hydrostatic:
        pimple += [
            Entry("hydrostaticInitialisation", Word("yes")),
            Entry("nHydrostaticCorrectors", 5),
        ]
    if _pressure_driven(snap):
        pimple.append(Entry("consistent", Word("yes")))
    if closed(snap.patches):
        # No opening fixes the pressure: its level is pinned at one cell (gauge zero).
        pimple += [
            Entry("pRefCell", 0),
            Entry("pRefValue", snap.p_ref if fluid_thermo.is_gas(snap) else 0),
        ]
    if gpu_fluid.on_gpu_fluid(snap):
        # One outer corrector is all gpuFluidFoam runs: PISO.
        pimple += [Entry("nOuterCorrectors", 1), Entry("nCorrectors", gpu_fluid.CORRECTORS)]
    elif gpu_species.on_gpu_species(snap):
        # And all gpuSpeciesFoam runs (it refuses more, measured).
        pimple += [Entry("nOuterCorrectors", 1), Entry("nCorrectors", gpu_species.CORRECTORS)]
    elif snap.transient:
        pimple += [Entry("nOuterCorrectors", 2), Entry("nCorrectors", 2)]
    else:
        pimple.append(
            Entry(
                "residualControl",
                Dict(
                    (
                        Entry(pressure, snap.residual_target),
                        Entry("U", snap.residual_target),
                        Entry(energy, heat_target or snap.residual_target),
                    )
                ),
            )
        )
    entries = [Entry("solvers", Dict(tuple(solvers))), Entry("PIMPLE", Dict(tuple(pimple)))]
    if not snap.transient:
        p_relax, eq_relax = _relaxation(snap)
        u_relax = eq_relax
        if heat_target is None and start_up.natural_convection(snap) and not snap.non_orthogonal:
            # Measured with the start-up: Ra 1e5 in 750 iterations instead of 919, and Ra 1e6, which
            # did not converge in 2,900 with the factors above, in 1,401.
            p_relax, u_relax = 0.7, 0.3

        def chosen(user: float | None, own: float) -> float:
            return own if user is None else user  # the user's factor, else this writer's (ADR-0045)

        entries.append(
            Entry(
                "relaxationFactors",
                Dict(
                    (
                        Entry(
                            "fields", Dict((Entry(pressure, chosen(snap.relax_pressure, p_relax)),))
                        ),
                        # `".*"` relaxes the turbulence equations too, as the incompressible
                        # writer's `".*" 0.9` does. Without it k-omega SST went to NaN in its
                        # first omega solve on the mixing elbow (1000 smoother sweeps, then nan).
                        Entry(
                            "equations",
                            Dict(
                                (
                                    Entry("U", chosen(snap.relax_velocity, u_relax)),
                                    Entry(energy, chosen(snap.relax_energy, eq_relax)),
                                    Entry('".*"', chosen(snap.relax_turbulence, eq_relax)),
                                )
                            ),
                        ),
                    )
                ),
            )
        )
    solution = turbulence.augment_solution(Dict(tuple(entries)), snap)
    return radiation.augment_solution(solution, snap)


# ---------------------------------------------------------------------- constant/


def _physical_properties(snap: SolveSnapshot) -> Dict:
    """The explicit thermodynamic model, generated from SI material properties."""
    return fluid_thermo.physical_properties(snap)


def _gravity(snap: SolveSnapshot) -> Dict:
    """`constant/g`: the snapshot's gravity, m/s². Zero is still written: the solver reads `g`
    whenever `0/p_rgh` exists (`buoyancy.C`, `MUST_READ`)."""
    gx, gy, gz = snap.gravity
    return Dict(
        (
            Entry("dimensions", _DIMS_ACCELERATION),
            Entry("value", Tuple_((float(gx), float(gy), float(gz)))),
        )
    )


def _p_ref(snap: SolveSnapshot) -> Dict:
    """`constant/pRef`: the operating pressure, Pa. `p = p_rgh + rho*gh + pRef`."""
    return Dict((Entry("dimensions", _DIMS_PRESSURE), Entry("value", float(snap.p_ref))))


# ---------------------------------------------------------------------- 0/


def _uniform(value: float) -> Raw:
    return Raw(f"uniform {float(value)}")


def _boundary(snap: SolveSnapshot, field: Any) -> Dict:
    """One `boundaryField` entry per patch, in the snapshot's order."""
    return Dict(tuple(Entry(condition.name, field(condition)) for condition in snap.patches))


def _volume_field(dims: Raw, internal: Raw, boundary: Dict) -> Dict:
    return Dict(
        (
            Entry("dimensions", dims),
            Entry("internalField", internal),
            Entry("boundaryField", boundary),
        )
    )


def _velocity(snap: SolveSnapshot) -> Dict:
    """`0/U`: the incompressible writer's velocity table, unchanged; for gpuSpeciesFoam a volume-
    flow inlet is its mean velocity (`gpu_species.fixed_velocity`), as the snapshot gives the
    other GPU engines."""
    on_gpu = gpu_species.on_gpu_species(snap)
    return _volume_field(
        _DIMS_VELOCITY,
        start_velocity(snap),
        _boundary(
            snap,
            lambda c: velocity_field(gpu_species.fixed_velocity(c) if on_gpu else c, snap.rho),
        ),
    )


def _pressure(snap: SolveSnapshot) -> Dict:
    """Absolute pressure: solved directly for ideal gases, derived from p_rgh otherwise."""
    p_ref = _uniform(snap.p_ref)
    start = _uniform(snap.p_ref + _start_pressure(snap))

    def entry(condition: PatchCondition) -> Dict:
        if condition.kind in CONSTRAINT_KINDS:
            return Dict((Entry("type", Word(condition.patch_type)),))
        if fluid_thermo.is_gas(snap):
            if condition.kind == "pressure_outlet" and condition.pressure_profile is not None:
                # Absolute: the gauge profile raised by the operating pressure.
                absolute = condition.pressure_profile.affine(1.0, snap.p_ref)
                return uniform_fixed_value(
                    function1(absolute), _uniform(start_value(absolute)).text
                )
            if condition.kind == "pressure_outlet":
                return Dict(
                    (
                        Entry("type", Word("fixedValue")),
                        Entry("value", _uniform(snap.p_ref + (condition.pressure or 0.0))),
                    )
                )
            if condition.kind == "pressure_inlet":
                return _total_pressure(snap, snap.p_ref + (condition.total_pressure or 0.0))
            return Dict((Entry("type", Word("zeroGradient")),))
        return Dict((Entry("type", Word("calculated")), Entry("value", p_ref)))

    return _volume_field(_DIMS_PRESSURE, start, _boundary(snap, entry))


def _start_pressure(snap: SolveSnapshot) -> float:
    """The starting gauge pressure, Pa."""
    return snap.initial.pressure if snap.initial is not None else 0.0


def _total_pressure(snap: SolveSnapshot, p0: float) -> Dict:
    """`totalPressure` on a pressure field in pascals: `p = p0 - rho |U|^2 / 2` on inflow, and for
    an ideal gas the isentropic relation with `psi` and the ratio of specific heats (the header's
    "compressible subsonic" and "compressible supersonic" modes)."""
    value = _uniform(p0)
    gas: tuple[Entry, ...] = ()
    if fluid_thermo.is_gas(snap):
        gas_constant = fluid_thermo.GAS_CONSTANT / snap.molar_mass
        gas = (
            Entry("psi", Word("psi")),
            Entry("gamma", float(f"{snap.cp / (snap.cp - gas_constant):.12g}")),
        )
    return Dict(
        (Entry("type", Word("totalPressure")), Entry("p0", value), *gas, Entry("value", value))
    )


def _p_rgh(snap: SolveSnapshot, *, hydrostatic: bool = False) -> Dict:
    """`0/p_rgh`: gauge, in pascals (**not** `p/rho`: this solver's pressure is a pressure).

    **An outlet is a `fixedValue` of `p - rho*g.c`**, one value at its centroid `c` (`hRef` is
    0): the static pressure the user set holds at the centroid and varies hydrostatically across
    the faces, as it does where the outlet opens into the same liquid at rest. Without gravity the
    value is the gauge `p`. Every other non-constraint patch is `fixedFluxPressure`, which is what
    makes the buoyant pressure balance a wall. The same dictionary is `0/ph_rgh` when the case
    starts hydrostatic (``hydrostatic``). Why not `prghPressure`: module docstring.

    **A pressure inlet is `totalPressure` on this field**, shifted by the same `rho*g.c` as an
    outlet, so two openings at one height with one pressure hold no flow between them. In the
    hydrostatic start the fluid is at rest and the total pressure is the static one.
    """
    gx, gy, gz = (float(component) for component in snap.gravity)

    def outlet_value(condition: PatchCondition) -> float:
        inlet = condition.kind == "pressure_inlet"
        gauge = float((condition.total_pressure if inlet else condition.pressure) or 0.0)
        if not _has_gravity(snap) or condition.centroid is None:
            return gauge
        cx, cy, cz = condition.centroid
        return round(gauge - snap.rho * (gx * cx + gy * cy + gz * cz), 6)

    def entry(condition: PatchCondition) -> Dict:
        if condition.kind in CONSTRAINT_KINDS:
            return Dict((Entry("type", Word(condition.patch_type)),))
        if condition.kind == "pressure_outlet" and condition.pressure_profile is not None:
            # The same hydrostatic shift at every time: the gauge profile moved by it.
            shift = outlet_value(condition) - float(condition.pressure or 0.0)
            shifted = condition.pressure_profile.affine(1.0, shift)
            return uniform_fixed_value(function1(shifted), _uniform(start_value(shifted)).text)
        if condition.kind == "pressure_inlet" and not hydrostatic:
            return _total_pressure(snap, outlet_value(condition))
        if condition.kind in ("pressure_outlet", "pressure_inlet"):
            return Dict(
                (
                    Entry("type", Word("fixedValue")),
                    Entry("value", _uniform(outlet_value(condition))),
                )
            )
        return Dict((Entry("type", Word("fixedFluxPressure")), Entry("value", _uniform(0.0))))

    return _volume_field(_DIMS_PRESSURE, _uniform(_start_pressure(snap)), _boundary(snap, entry))


def _fixed_temperature(condition: PatchCondition) -> Dict:
    """A fixed temperature: constant, or following its profile in time (ADR-0022 addendum)."""
    profile = condition.temperature_profile
    if profile is not None:
        return uniform_fixed_value(function1(profile), _uniform(start_value(profile)).text)
    return Dict(
        (
            Entry("type", Word("fixedValue")),
            Entry("value", _uniform(condition.temperature or 0.0)),
        )
    )


def wall_temperature(  # noqa: PLR0911 - one return per thermal kind
    condition: PatchCondition, initial: Raw
) -> Dict:
    """One patch's entry in `0/T`; a solid region's outer walls take the same ones."""
    thermal = condition.thermal
    if (
        thermal is None
    ):  # a constraint patch (symmetry, empty, wedge): `_validate` refused every other `None`
        return Dict((Entry("type", Word(condition.patch_type)),))
    if thermal == "fixedValue":
        return _fixed_temperature(condition)
    if thermal == "inletOutlet":
        backflow = _uniform(condition.temperature or 0.0)
        return Dict(
            (
                Entry("type", Word("inletOutlet")),
                Entry("inletValue", backflow),
                Entry("value", backflow),
            )
        )
    if thermal == "deviceExhaust":
        # The air leaves a device at its intake's mean temperature (OpenFOAM 14's
        # `outletMappedUniformInlet`, which has no offset); the device's heat is added in the
        # cells beside the exhaust by `constant/fvModels` (`_device_heat`).
        return Dict(
            (
                Entry("type", Word("outletMappedUniformInlet")),
                Entry("outletPatch", Word(condition.partner_patch or "")),
                Entry("value", initial),
            )
        )
    if thermal == "coupled":
        # The wall shared with another region (ADR-0042): temperature and flux continuous.
        return Dict((Entry("type", Word("coupledTemperature")), Entry("value", initial)))
    if thermal == "heatFlux":
        # `q` is a Function1 of time, hence `constant`; positive heats the fluid.
        return Dict(
            (
                Entry("type", Word("externalTemperature")),
                Entry("q", Raw(f"constant {float(condition.heat_flux or 0.0)}")),
                Entry("value", initial),
            )
        )
    if thermal == "convection":
        # `q = h (Ta - T)` added to the conduction in the wall cell: the same condition as the
        # heat flux, with its `h` (a field on the patch) and `Ta` (a function of time).
        return Dict(
            (
                Entry("type", Word("externalTemperature")),
                Entry("h", _uniform(condition.heat_transfer_coefficient or 0.0)),
                Entry("Ta", Raw(f"constant {float(condition.ambient_temperature or 0.0)}")),
                Entry("value", initial),
            )
        )
    return Dict((Entry("type", Word("zeroGradient")),))


def _temperature(snap: SolveSnapshot) -> Dict:
    """`0/T`: the material's `T_ref` inside (the species engine's initial temperature), and one
    condition per patch from its `thermal`."""
    chosen = snap.initial.temperature if snap.initial is not None else None
    own = snap.species.initial_temperature if snap.species is not None else snap.T_ref
    initial = _uniform(own if chosen is None else chosen)

    def entry(condition: PatchCondition) -> Dict:
        radiating = radiation.wall_temperature(snap, condition, initial)
        return radiating if radiating is not None else wall_temperature(condition, initial)

    return _volume_field(_DIMS_TEMPERATURE, initial, _boundary(snap, entry))
