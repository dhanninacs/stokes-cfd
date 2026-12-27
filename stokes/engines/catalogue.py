"""The solver engines this build can write and run (ADR-0011, T-214a).

**One engine, and the list says why.** The skeleton solves the duct with OpenFOAM 14's
`incompressibleFluid` and nothing else; every other engine joins this tuple with its own task,
which is
why `built` and `why` are fields rather than a name being absent. A caller that asks for an
engine not
here gets `SolveInvalid` naming what is available, rather than a case written for a solver
that does not
exist.

## Why an engine is not just a string

`turbulence` is per engine: `of14.incompressibleFluid` can express a laminar model now, and
`kOmegaSST`
joins it later. A UI that offered every turbulence model for every engine would offer
combinations this
writer refuses, so the catalogue is where the pairing is stated once.
"""

from __future__ import annotations

from dataclasses import dataclass

from stokes.compile.snapshot import COUPLED_KINDS
from stokes.compile.snapshot import KINDS as WRITER_KINDS
from stokes.engines.free_surface import ENGINE_SPEC as _FREE_SURFACE
from stokes.engines.free_surface import (
    FREE_SURFACE_ENGINE,
    FREE_SURFACE_KINDS,
    GPU_FREE_SURFACE_ENGINE,
    GPU_FREE_SURFACE_KINDS,
)
from stokes.engines.free_surface import GPU_ENGINE_SPEC as _GPU_FREE_SURFACE
from stokes.engines.turbulence import names_for
from stokes.run.errors import SolveInvalid

#: The one engine an energy case may use (ADR-0027 decision 1). Named here so the settings node,
#: the refusal in `solve.configure` and the check in `solve.check` say the same id.
ENERGY_ENGINE = "of14.fluid"
#: Species transport and combustion (ADR-0052): `foamRun -solver multicomponentFluid` on an
#: ideal-gas mixture from a reaction mechanism. Always solves energy.
SPECIES_ENGINE = "of14.multicomponentFluid"
#: coupledSimpleFoam (ADR-0044): steady incompressible, run on any host that has it (Linux, WSL,
#: or FoamWin built with its `scripts/build-coupled.sh`).
COUPLED_ENGINE = "coupled.simple"
#: The same coupledSimpleFoam with its linear algebra on one NVIDIA GPU (NVIDIA AmgX, ADR-0049):
#: one rank, the coupled p-U system and the temperature on the GPU.
GPU_ENGINE = "coupled.gpu"
#: gpuSimpleFoam (ADR-0054): the incompressible case's steady SIMPLE iteration on one NVIDIA GPU.
GPU_SIMPLE_ENGINE = "gpu.simple"
#: gpuPimpleFoam (ADR-0061): the incompressible case's transient PISO step on one NVIDIA GPU.
GPU_PIMPLE_ENGINE = "gpu.pimple"
#: gpuFluidFoam (ADR-0062 M4): the thermal engine's closed Boussinesq case, transient, on one
#: NVIDIA GPU. Always solves energy.
GPU_FLUID_ENGINE = "gpu.fluid"
#: The condition kinds its writer takes (`stokes.compile.of14.gpu_fluid.KINDS`; a test holds the
#: two together, because importing the writer here would load the whole case package).
GPU_FLUID_KINDS: tuple[str, ...] = ("wall", "unassigned", "slip_wall")
#: gpuSpeciesFoam (ADR-0062 M4b): the species engine's inert ideal-gas case, transient, on one
#: NVIDIA GPU. Always solves energy.
GPU_SPECIES_ENGINE = "gpu.species"
#: Its writer's kinds (`stokes.compile.of14.gpu_species.KINDS`, held together by a test).
GPU_SPECIES_KINDS: tuple[str, ...] = (
    "velocity_inlet",
    "volume_flow_inlet",
    "pressure_outlet",
    "wall",
    "unassigned",
    "empty",
)
#: gpuAdjointFoam (ADR-0062 M4b): the adjoint engine's pressure-loss case on one NVIDIA GPU.
GPU_ADJOINT_ENGINE = "gpu.adjoint"
#: Its writer's kinds (`stokes.compile.of14.gpu_adjoint.KINDS`, held together by a test).
GPU_ADJOINT_KINDS: tuple[str, ...] = (
    "velocity_inlet",
    "volume_flow_inlet",
    "pressure_outlet",
    "wall",
    "unassigned",
    "empty",
)
#: The engines that transport species: OpenFOAM's `multicomponentFluid` and its GPU twin.
SPECIES_ENGINES: tuple[str, ...] = (SPECIES_ENGINE, GPU_SPECIES_ENGINE)
#: The adjoint engines: Foundation's (or the open-source) adjoint and the GPU twin.
ADJOINT_ENGINES: tuple[str, ...] = ("of14.adjoint", GPU_ADJOINT_ENGINE)
#: The engines coupledSimpleFoam runs.
COUPLED_ENGINES: tuple[str, ...] = (COUPLED_ENGINE, GPU_ENGINE)
#: The engines that always solve energy with buoyancy: OpenFOAM's `fluid` solver and its GPU twin.
THERMAL_ENGINES: tuple[str, ...] = (ENERGY_ENGINE, GPU_FLUID_ENGINE)
#: The engines that solve a temperature: the thermal engines, and coupledSimpleFoam's passive
#: scalar (no buoyancy, constant properties). The settings' `energy` switch is allowed on these.
ENERGY_ENGINES: tuple[str, ...] = (
    ENERGY_ENGINE,
    SPECIES_ENGINE,
    COUPLED_ENGINE,
    GPU_ENGINE,
    GPU_FLUID_ENGINE,
    GPU_SPECIES_ENGINE,
)


def solves_species(engine_id: str) -> bool:
    """Whether ``engine_id`` transports species (ADR-0052, ADR-0062 M4b)."""
    return engine_id in SPECIES_ENGINES


def solves_energy(engine_id: str) -> bool:
    """Whether ``engine_id`` can solve the energy equation in some form."""
    return engine_id in ENERGY_ENGINES


@dataclass(frozen=True)
class EngineSpec:
    """One solver: what it is called, what it can express, and whether it is built."""

    id: str
    label: str
    built: bool
    turbulence: tuple[str, ...]
    why: str = ""
    #: The boundary condition kinds its case writer can express. Taken from the writer's own list
    #: (`stokes.compile.snapshot.KINDS`) so a kind cannot be offered that the writer then refuses;
    #: a writer that differs gets its own tuple.
    kinds: tuple[str, ...] = WRITER_KINDS

    def supports(self, kind: str) -> bool:
        """Whether this engine's writer can express a condition kind."""
        return kind in self.kinds

    @property
    def available(self) -> bool:
        """Whether a case can be written for it now."""
        return self.built


# : Every engine the product knows about. **Unbuilt ones are listed with `why`**, so a UI can
# show what
#: is coming without offering it, and the refusal can say which is which.
ENGINES: tuple[EngineSpec, ...] = (
    EngineSpec(
        "of14.incompressibleFluid",
        "OpenFOAM 14 · Incompressible flow",
        True,
        names_for("of14.incompressibleFluid"),
    ),
    EngineSpec(
        ENERGY_ENGINE, "OpenFOAM 14 · Thermal / compressible flow", True, names_for(ENERGY_ENGINE)
    ),
    EngineSpec(
        SPECIES_ENGINE,
        "OpenFOAM 14 · Species and combustion",
        True,
        names_for(SPECIES_ENGINE),
        why="Species transport and finite-rate chemistry in an ideal-gas mixture (OpenFOAM's "
        "multicomponentFluid): a reaction mechanism (GRI-Mech 3.0, hydrogen-oxygen, or your own "
        "Cantera file), laminar or EDC combustion, inlet compositions, and the species fields in "
        "Results. Always solves energy; no gravity. Chemistry dominates the run time: use "
        "several cores.",
    ),
    # ADR-0059: two fluids that do not mix, and the surface between them.
    EngineSpec(
        FREE_SURFACE_ENGINE,
        _FREE_SURFACE["label"],
        True,
        names_for(FREE_SURFACE_ENGINE),
        why=_FREE_SURFACE["why"],
        kinds=FREE_SURFACE_KINDS,
    ),
    # ADR-0038: Foundation 14's adjointShapeOptimisationFoam with its porosity off, for the wall
    # sensitivity of the pressure loss. Stable for laminar flow only (measured), so laminar only.
    # ADR-0041: the flow split's adjoint is adjointFoam; the objective picks the program.
    EngineSpec(
        "of14.adjoint",
        "OpenFOAM 14 · Adjoint (laminar)",
        True,
        ("laminar",),
        kinds=(
            "velocity_inlet",
            "volume_flow_inlet",
            "pressure_outlet",
            "wall",
            "symmetry",
            "empty",
            "wedge",
        ),
    ),
    EngineSpec(
        COUPLED_ENGINE,
        "coupledSimpleFoam · Coupled incompressible",
        True,
        names_for(COUPLED_ENGINE),
        why="Solves velocity and pressure as one coupled system: steady, or transient with a "
        "fixed time step on one region (FoamWin v14.0.0-win.14 or later; a larger step than "
        "PISO holds), laminar, k-epsilon or k-omega SST, with an optional passive temperature "
        "(no buoyancy). "
        "Several times faster than SIMPLE on long or large 3D through-flow cases, run on "
        "2 or more cores. With FoamWin v14.0.0-win.18 it also solves conjugate heat transfer "
        "on a multi-region mesh, any number of fluid streams and solids, on several cores "
        "(4-15x foamMultiRun on OpenFOAM's heatedDuct). Parallel runs need its PETSc build: a "
        "Linux or WSL host, or a FoamWin with the PETSc build of coupledSimpleFoam and "
        "Microsoft MPI installed; otherwise FoamWin runs it on one core (serial, Eigen backend).",
        kinds=COUPLED_KINDS,
    ),
    EngineSpec(
        GPU_ENGINE,
        "Coupled · GPU (NVIDIA, gpuSimpleFoam)",
        True,
        names_for(GPU_ENGINE),
        why="The coupled method with every part of the outer iteration on one NVIDIA GPU "
        "(gpuSimpleFoam's coupled mode): assembly, the block solve, turbulence and the "
        "temperature, on one core. Same models and limits as the coupled engine, conjugate heat "
        "transfer on multi-region meshes included (any number of fluids and solids). 2-4x "
        "coupledSimpleFoam's earlier AmgX build; OpenFOAM's shell-and-tube exchanger (1.1M "
        "cells) converged in 713 s against 1110 s on 8 CPU cores. Needs FoamWin "
        "v14.0.0-win.18 or later (bin/amgx/gpuSimpleFoam.exe) or gpuSimpleFoam on Linux, and "
        "the CUDA 12 runtime.",
        kinds=COUPLED_KINDS,
    ),
    EngineSpec(
        GPU_SIMPLE_ENGINE,
        "gpuSimpleFoam · Incompressible on the GPU (NVIDIA)",
        True,
        names_for(GPU_SIMPLE_ENGINE),
        why=(
            "OpenFOAM's steady SIMPLE iteration for incompressible flow with all of it on one "
            "NVIDIA GPU: momentum, pressure, turbulence and the corrections. Laminar, k-epsilon, "
            "realizable k-epsilon or k-omega SST (win.18); velocity inlets, pressure outlets, "
            "walls and symmetry; "
            "steady, one core, no energy. Gives foamRun's answer: Stokes' 40k-cell duct converged"
            " to the same fields (0.07 % in U) 5x faster than serial foamRun; FoamWin measured "
            "12-23x foamRun on 10 cores at 0.6-1M cells. Needs FoamWin v14.0.0-win.13 or later "
            "(bin/amgx/gpuSimpleFoam.exe; win.17 for gpuAMG) or gpuSimpleFoam on Linux, and the "
            "CUDA 12 runtime."
        ),
        kinds=(
            "velocity_inlet",
            "volume_flow_inlet",
            "pressure_outlet",
            "wall",
            "slip_wall",
            "symmetry",
            "unassigned",
        ),
    ),
    EngineSpec(
        GPU_PIMPLE_ENGINE,
        "gpuPimpleFoam · Transient incompressible on the GPU (NVIDIA)",
        True,
        names_for(GPU_PIMPLE_ENGINE),
        why=(
            "OpenFOAM's transient incompressible PISO step with all of it on one NVIDIA GPU: "
            "momentum, the pressure correctors, turbulence and the time-step control. Laminar, "
            "k-epsilon, realizable k-epsilon or k-omega SST; velocity inlets, pressure outlets, "
            "walls and symmetry, an inlet velocity or outlet pressure that varies in time; "
            "transient, one core, no energy. Gives foamRun's answer: OpenFOAM's tutorials matched "
            "foamRun to 1e-10 of each field's range, step for step. Needs gpuSimpleFoam's "
            "gpuPimpleFoam: a FoamWin that ships bin/amgx/gpuPimpleFoam.exe, or gpuPimpleFoam on "
            "Linux, and the CUDA 12 runtime."
        ),
        kinds=(
            "velocity_inlet",
            "volume_flow_inlet",
            "pressure_outlet",
            "wall",
            "slip_wall",
            "symmetry",
            "unassigned",
        ),
    ),
    # ADR-0062 M4: two more GPU programs of the same repository. Both are experimental there, on
    # its `main` since 2026-12-20 and in no FoamWin release yet.
    EngineSpec(
        GPU_FLUID_ENGINE,
        "gpuFluidFoam · Buoyant flow in a closed volume on the GPU (NVIDIA, experimental)",
        True,
        names_for(GPU_FLUID_ENGINE),
        why=(
            "OpenFOAM's buoyant thermal solver with each time step on one NVIDIA GPU "
            "(gpuFluidFoam): natural convection of a Boussinesq fluid in a closed volume. "
            "Experimental: in no FoamWin release yet (build it from its repository), and a case "
            "written here has been checked against foamRun on one small case only. Transient "
            "with a fixed or adaptive time step, laminar, one core; every boundary a still or "
            "slip wall at a fixed temperature or adiabatic; no inlets or outlets, no steady "
            "run, no heat flux, zones or radiation. The energy is convected first-order upwind, "
            "so a plume is more smeared than with the OpenFOAM 14 thermal engine, and the "
            "temperature is not limited. Monitors are read after the run. Needs gpuFluidFoam "
            "on the host and the CUDA 12 runtime."
        ),
        kinds=GPU_FLUID_KINDS,
    ),
    EngineSpec(
        GPU_FREE_SURFACE_ENGINE,
        _GPU_FREE_SURFACE["label"],
        True,
        names_for(GPU_FREE_SURFACE_ENGINE),
        why=_GPU_FREE_SURFACE["why"],
        kinds=GPU_FREE_SURFACE_KINDS,
    ),
    # ADR-0062 M4b: two more programs of the same repository, on its `main` since 2026-12-20.
    EngineSpec(
        GPU_SPECIES_ENGINE,
        "gpuSpeciesFoam · Inert gas mixing on the GPU (NVIDIA, experimental)",
        True,
        names_for(GPU_SPECIES_ENGINE),
        why=(
            "OpenFOAM's species solver (multicomponentFluid) for inert species, with each time "
            "step on one NVIDIA GPU (gpuSpeciesFoam): an ideal-gas mixture from a mechanism, "
            "its species carried and mixed, no reactions. Experimental: in no FoamWin release "
            "yet (build it from its repository), and a case written here has been checked "
            "against foamRun on one small case only. Transient, laminar, one core; velocity "
            "inlets, pressure outlets, still walls at a fixed temperature or adiabatic, and "
            "2D cases; no reactions, pressure inlets, flow-rate conditions, symmetry, values "
            "that vary in time, zones or radiation. The temperature is not limited. Monitors "
            "are read after the run. Needs gpuSpeciesFoam on the host and the CUDA 12 runtime."
        ),
        kinds=GPU_SPECIES_KINDS,
    ),
    EngineSpec(
        GPU_ADJOINT_ENGINE,
        "gpuAdjointFoam · Adjoint (laminar) on the GPU (NVIDIA, experimental)",
        True,
        names_for(GPU_ADJOINT_ENGINE),
        why=(
            "Foundation's adjointShapeOptimisationFoam with the whole iteration on one NVIDIA "
            "GPU (gpuAdjointFoam): the primal flow and its adjoint for the wall sensitivity of "
            "the pressure loss. Experimental: in no FoamWin release yet (build it from its "
            "repository), and it has been checked against adjointShapeOptimisationFoam on one "
            "small case only. Steady, laminar, one core; velocity inlets, pressure outlets, "
            "walls and 2D cases; the inlet patch must be named 'inlet', as for the CPU adjoint. "
            "No flow split, symmetry or wedge. Needs gpuAdjointFoam on the host and the CUDA 12 "
            "runtime."
        ),
        kinds=GPU_ADJOINT_KINDS,
    ),
)


#: The programs each engine runs on a host, in run order: the ones a host is asked about before
#: it is offered the engine (`solve.engines`' `needs`, the host check, the estimate). Each solver
#: is its writer's `APPLICATION` (a test holds them together); the species engines convert the
#: mechanism with `chemkinToFoam` first. Monitors read after a run use `foamPostProcess`, which
#: every install has. **`coupled.gpu` is gpuSimpleFoam's coupled mode** (ADR-0055), not
#: coupledSimpleFoam's AmgX build, which it was until 2026-12-13.
ENGINE_PROGRAMS: dict[str, tuple[str, ...]] = {
    "of14.incompressibleFluid": ("foamRun",),
    ENERGY_ENGINE: ("foamRun",),
    SPECIES_ENGINE: ("chemkinToFoam", "foamRun"),
    "of14.incompressibleVoF": ("foamRun",),
    "of14.adjoint": ("adjointShapeOptimisationFoam",),
    "coupled.simple": ("coupledSimpleFoam",),
    "coupled.gpu": ("gpuSimpleFoam",),
    "gpu.simple": ("gpuSimpleFoam",),
    "gpu.pimple": ("gpuPimpleFoam",),
    "gpu.fluid": ("gpuFluidFoam",),
    "gpu.vof": ("gpuVoFFoam",),
    "gpu.species": ("chemkinToFoam", "gpuSpeciesFoam"),
    "gpu.adjoint": ("gpuAdjointFoam",),
}


def engine_needs(engine_id: str) -> tuple[str, ...]:
    """The programs ``engine_id`` runs on a host; nothing for an unknown id (this is a question
    about a host, and `engine()` is where a wrong id is refused)."""
    return ENGINE_PROGRAMS.get(engine_id, ())


def engine_solver_program(engine_id: str) -> str | None:
    """The program that solves for ``engine_id`` (the last it runs); None for an unknown id."""
    needs = engine_needs(engine_id)
    return needs[-1] if needs else None


def engine(engine_id: str) -> EngineSpec:
    """The spec for an id, or `SolveInvalid` naming the ones that exist."""
    if engine_id == "of14.kOmegaSST":
        engine_id = "of14.incompressibleFluid"
    for spec in ENGINES:
        if spec.id == engine_id:
            return spec
    known = ", ".join(spec.id for spec in ENGINES)
    raise SolveInvalid(
        f"{engine_id!r} is not a solver this build knows; it has {known}",
        details={"code": "solve.invalid", "engine": engine_id, "known": list(known.split(", "))},
    )


def kinds_for(engine_id: str | None) -> tuple[str, ...]:
    """The condition kinds an engine's writer can express; the shared writer list when the id is
    empty or unknown (the engine itself is refused elsewhere, with a better message)."""
    try:
        return engine(engine_id or "").kinds
    except SolveInvalid:
        return WRITER_KINDS


#: Why a kind is greyed out, in the few words a tooltip has room for.
UNSUPPORTED_KIND_REASON = "Not in this solver yet"


def built_engines() -> tuple[EngineSpec, ...]:
    """The engines a case can be written for now."""
    return tuple(spec for spec in ENGINES if spec.available)
