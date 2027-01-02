"""The `solver_settings` node type (ADR-0011, T-214a).

One node under the existing structural group:

    /solver/settings    solver_settings   the engine, the model and the run controls

## Why this is not part of `/mesh/settings`

Meshing and solving are separate steps with separate lifetimes: a mesh is made once and solved
several
times with different models, and a solve reads a mesh rather than producing one. Sharing a
node would
make every mesh edit look like a solve edit.

## Everything numeric is a quantity, and the unitless things say so

`slice_origin` is a **length**; `slice_normal` and `residual_target` are dimensionless and
take `number`
or `array` accordingly. A bare float for a physical value is the bug ADR-0024 exists to
prevent, so the
only parameters without a dimension here are the ones that genuinely have none.

## Import rule

Standard library at module level; the specs are built inside `solver_specs`, which imports the
schema.
`stokes.model.schema` imports this module while registering, so anything heavy here would land in
``import stokes.api`` — which has a 300 ms budget.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from stokes.engines.turbulence import MODEL_NAMES


def _positive_solver_value(_node: object, value: Any) -> Any:  # Any: stored JSON or QuantityValue
    """Protect unit-aware time and initialization parameters on every API write."""
    import math

    from stokes.errors import ValidationError
    from stokes.model.nodes import QuantityValue

    number = value.value if isinstance(value, QuantityValue) else value
    if (
        isinstance(number, bool)
        or not isinstance(number, (int, float))
        or not math.isfinite(number)
        or number <= 0
    ):
        raise ValidationError(
            "solver time, molecular mass and turbulence initialization values "
            "must be positive and finite"
        )
    return value


#: The most outlets a flow split names; more than any port count a case reaches.
MAX_ADJOINT_OUTLETS = 64


def _outlet_names(_node: object, value: Any) -> Any:  # Any: stored JSON
    """``adjoint_outlets`` is a list of distinct boundary names (ADR-0041); empty means every
    pressure outlet. Whether each is a pressure outlet is the writer's check, against the mesh."""
    from stokes.errors import ValidationError

    if value is None:
        return []
    if (
        not isinstance(value, list)
        or len(value) > MAX_ADJOINT_OUTLETS
        or not all(isinstance(v, str) and v and len(v) <= 128 for v in value)
        or len(set(value)) != len(value)
    ):
        raise ValidationError("the adjoint outlets are a list of different boundary names")
    return value


#: Where a foamRun engine solves its pressure (ADR-0051): GAMG on the CPU, or on the GPU with
#: NVIDIA AmgX (`gpu`) or FoamWin's gpuAMG (`gpu_amg`, win.17).
PRESSURE_SOLVERS: tuple[str, ...] = ("cpu", "gpu", "gpu_amg")

#: The under-relaxation factors a user may set (ADR-0045). Each is optional: unset, the engine's
#: own value is written (see `stokes.compile.relaxation`).
RELAXATION_PARAMS: tuple[str, ...] = (
    "relax_pressure",
    "relax_velocity",
    "relax_turbulence",
    "relax_energy",
)


def _relaxation_factor(_node: object, value: Any) -> Any:  # Any: stored JSON (float or None)
    """A relaxation factor is in (0, 1], or unset (None) for the engine's own value."""
    import math

    from stokes.errors import ValidationError

    if value is None:
        return value
    if not math.isfinite(value) or not 0.0 < value <= 1.0:
        raise ValidationError(
            f"a relaxation factor must be greater than 0 and at most 1; got {value}",
            details={"code": "solve.invalid", "relaxation": value},
        )
    return value


if TYPE_CHECKING:  # pragma: no cover - typing only, so the import stays out of the module load
    from stokes.model.schema import NodeSpec, NodeTypeRegistry

#: Where the solve settings live. One node, like `/mesh/settings`.
SETTINGS_PATH = "/solver/settings"

#: The group the settings sit under, part of the skeleton.
SOLVER_PATH = "/solver"

#: A host name, shared with `mesh_settings` so the two forms accept the same names (ADR-0024).
#: Imported in `solver_specs`, keeping this module's module-level imports to the standard library.

#: The values the model accepts; the catalogue says which engine offers which.
TURBULENCE: tuple[str, ...] = MODEL_NAMES
#: ADR-0052: the mechanisms (stokes.physics.species.mechanism.SOURCES), combustion models and
#: composition bases of the species engine.
SPECIES_MECHANISMS: tuple[str, ...] = ("gri30", "h2o2", "file")
COMBUSTION_MODELS: tuple[str, ...] = ("laminar", "EDC")
#: Where the species engine integrates each cell's chemistry (ADR-0053).
CHEMISTRY_SOLVERS: tuple[str, ...] = ("cpu", "gpu")
COMPOSITION_BASES: tuple[str, ...] = ("mass", "mole")
#: What a solve starts from (ADR-0022 addenda 2026-12-15 and 2027-01-01); `rest` is what every run
#: before the setting started from.
BRING_BACK: tuple[str, ...] = ("results", "latest", "all")
"""What comes home from another computer after a run (`stokes.run.bring_back`)."""

INITIAL_FIELDS: tuple[str, ...] = (
    "automatic",
    "rest",
    "inlets",
    "values",
    "potential",
    "coarse",
)
#: A species name as mechanisms spell them (CH2(S), C2H5+), and a composition's characters; the
#: grammar itself is checked against the mechanism (stokes.physics.species.composition).
SPECIES_NAME_PATTERN = r"[A-Za-z][A-Za-z0-9()\-+*_]{0,31}"
COMPOSITION_PATTERN = r"[A-Za-z0-9()\-+*_:=.,; ]{0,4000}"
#: Thermal radiation (ADR-0058): none, or the two models `stokes.compile.of14.radiation` writes.
RADIATION_MODELS: tuple[str, ...] = ("none", "P1", "fvDOM")
#: The settings only a run with radiation reads.
RADIATION_PARAMS: tuple[str, ...] = (
    "absorption_coefficient",
    "wall_emissivity",
    "radiation_azimuthal",
    "radiation_polar",
    "radiation_interval",
    "relax_radiation",
)
#: The settings only the species engine reads (ADR-0052 decision 4).
SPECIES_PARAMS: tuple[str, ...] = (
    "mechanism",
    "mechanism_file",
    "reactions",
    "combustion_model",
    "chemistry_solver",
    "inert_specie",
    "composition_basis",
    "initial_composition",
    "initial_temperature",
)


def _radiation_params(spec: Any) -> tuple[Any, ...]:  # Any: ParamSpec, imported on call
    """Thermal radiation's settings (ADR-0058)."""
    from stokes.model.schema import validate_absorption, validate_emissivity

    return (
        spec(
            "radiation",
            "enum",
            label="Radiation",
            default="none",
            choices=RADIATION_MODELS,
            doc="Heat exchanged as thermal radiation, with of14.fluid (one region or several) and "
            "energy on. fvDOM follows rays in a set of directions: any gas, a transparent one "
            "included. P1 solves one diffusion equation: cheap, for a gas that absorbs "
            "(absorption coefficient times size about 1 or more). It matters when surfaces are "
            "hundreds of degrees apart, or the air beside them is nearly still: "
            "solve.radiation_advice compares it with convection.",
        ),
        spec(
            "absorption_coefficient",
            "quantity",
            label="Absorption coefficient",
            dimension="absorption_coefficient",
            default=0.0,
            validate=validate_absorption,
            doc="With radiation: how much of a ray the gas absorbs per length (grey, and it emits "
            "as much). 0 is a transparent gas, such as dry air over a few metres; P1 needs more "
            "than 0. A region's own value goes before it.",
        ),
        spec(
            "wall_emissivity",
            "number",
            label="Wall emissivity",
            default=0.9,
            validate=validate_emissivity,
            doc="With radiation: the emissivity of every wall that has none of its own, above 0 "
            "and at most 1 (1 is black). Give bare or polished metal its own: it is far lower.",
        ),
        spec(
            "radiation_azimuthal",
            "int",
            label="Azimuthal angles",
            default=3,
            doc="fvDOM: directions per quarter turn about z. A 3D case has 4 x azimuthal x polar "
            "directions in all, a 2D one 4 x azimuthal. More is closer to the answer and slower: "
            "in a square cavity 3, 6 and 12 gave the exact heat to 2.2, 0.3 and 0.01 %.",
        ),
        spec(
            "radiation_polar",
            "int",
            label="Polar angles",
            default=6,
            doc="fvDOM, in 3D: directions per half turn from +z to -z. An even number: with an "
            "odd one a wall facing z takes in too little (9.5 % less with 5).",
        ),
        spec(
            "radiation_interval",
            "int",
            label="Solve radiation every",
            default=1,
            doc="With radiation: iterations (or time steps) per radiation solve. More saves time "
            "on a large fvDOM case but settles more slowly, and the run may stop between two "
            "solves, so check the heat balance.",
        ),
        spec(
            "relax_radiation",
            "number",
            label="Wall radiation relaxation",
            optional=True,
            validate=_relaxation_factor,
            doc="With radiation: under-relaxation of the temperature of the walls that are not "
            "held at one, above 0 and at most 1. Empty: worked out for each wall from the hottest "
            "temperature set, the cell size and the conductivity. Lower it if a wall's "
            "temperature swings or runs away.",
        ),
    )


def solver_specs() -> tuple[NodeSpec, ...]:
    """The `solver_settings` type, built on call like the geometry, mesh and study types."""
    from stokes.cores import validate_core_count
    from stokes.hostnames import HOST_NAME_PATTERN
    from stokes.model.schema import NodeSpec, ParamSpec

    return (
        NodeSpec(
            "solver_settings",
            "Solver settings",
            params=(
                ParamSpec(
                    "engine",
                    "string",
                    label="Engine",
                    default="of14.incompressibleFluid",
                    doc="The solver that writes and runs the case (stokes/engines/catalogue.py).",
                ),
                ParamSpec(
                    "host",
                    "string",
                    label="Host",
                    default="",
                    pattern=HOST_NAME_PATTERN,
                    doc="The machine that runs the solver; empty uses the Compute default.",
                ),
                ParamSpec(
                    "turbulence",
                    "enum",
                    label="Turbulence",
                    default="laminar",
                    choices=TURBULENCE,
                    doc="The Foundation 14 momentum-transport model. The engine catalogue "
                    "states which models are registered for each solver.",
                ),
                ParamSpec(
                    "energy",
                    "bool",
                    label="Energy equation",
                    default=False,
                    doc="Solve the energy equation (temperature). Needs the of14.fluid engine "
                    "(any of its flow models, steady or transient), gpu.fluid (a closed "
                    "Boussinesq volume, transient, laminar), or coupled.simple or "
                    "coupled.gpu, whose temperature is a passive scalar (no buoyancy; with "
                    "several regions, constant-density fluids and their solids). Inlets then "
                    "take a temperature.",
                ),
                ParamSpec(
                    "density_model",
                    "enum",
                    label="Density model",
                    default="constant",
                    choices=("constant", "perfectGas", "Boussinesq"),
                    doc="Constant density, compressible perfect gas, or Boussinesq: constant "
                    "density with buoyancy from temperature, rho (1 - beta (T - T_ref)), beta "
                    "from the material's density law (1/T for an ideal gas). Perfect gas and "
                    "Boussinesq need the fluid engine and energy; Boussinesq needs gravity to "
                    "have an effect. Boussinesq is experimental: a warm cavity and a heated duct "
                    "agree with theory, but a heated test room lost 70-85 % of its heat before a "
                    "correction and has not been run again, so check its heat balance.",
                ),
                ParamSpec(
                    "molar_mass",
                    "quantity",
                    label="Molar mass",
                    dimension="molar_mass",
                    default=0.02897,
                    validate=_positive_solver_value,
                    doc="Gas molecular mass; stored in kg/mol.",
                ),
                *_radiation_params(ParamSpec),
                # ADR-0052: species transport and combustion, read by of14.multicomponentFluid.
                ParamSpec(
                    "mechanism",
                    "enum",
                    label="Reaction mechanism",
                    default="gri30",
                    choices=SPECIES_MECHANISMS,
                    doc="Species engine only: the species, thermo, transport and reactions. gri30 "
                    "is GRI-Mech 3.0 (methane, natural gas); h2o2 is hydrogen-oxygen; file reads "
                    "a Cantera YAML mechanism named in Mechanism file.",
                ),
                ParamSpec(
                    "mechanism_file",
                    "string",
                    label="Mechanism file",
                    default="",
                    pattern=r"[^\n\r\x00]{0,1024}",
                    doc="Species engine with mechanism file: a Cantera YAML mechanism, inside the "
                    "project folder or your home folder, at most 4 MiB.",
                ),
                ParamSpec(
                    "reactions",
                    "bool",
                    label="Reactions",
                    default=True,
                    doc="Species engine only: on solves finite-rate chemistry; off transports and "
                    "mixes the species without reacting them.",
                ),
                ParamSpec(
                    "combustion_model",
                    "enum",
                    label="Combustion model",
                    default="laminar",
                    choices=COMBUSTION_MODELS,
                    doc="Species engine with reactions: laminar uses each cell's own kinetics; "
                    "EDC (eddy-dissipation concept) limits them by turbulent mixing and needs a "
                    "RAS turbulence model.",
                ),
                ParamSpec(
                    "chemistry_solver",
                    "enum",
                    label="Chemistry solver",
                    default="cpu",
                    choices=CHEMISTRY_SOLVERS,
                    doc="Species engine with reactions: where each cell's chemistry is "
                    "integrated. cpu: OpenFOAM's seulex, cell by cell (the default). gpu, "
                    "experimental: every cell at once on an NVIDIA GPU, the same mechanism (one "
                    "process: Cores must be 1; needs FoamWin's bin/amgx with libgpuChemistry.dll). "
                    "About 6x faster on a hydrogen counter-flow ignition, but its flame does not "
                    "yet match seulex's: run to steady state it settled in a different place, for "
                    "a cause still open. Use it for previews, not results.",
                ),
                ParamSpec(
                    "inert_specie",
                    "string",
                    label="Inert species",
                    default="N2",
                    pattern=SPECIES_NAME_PATTERN,
                    doc="Species engine only: the species whose mass fraction makes the rest sum "
                    "to one (OpenFOAM's defaultSpecie).",
                ),
                ParamSpec(
                    "composition_basis",
                    "enum",
                    label="Composition basis",
                    default="mass",
                    choices=COMPOSITION_BASES,
                    doc="Species engine only: whether compositions are mass or mole fractions.",
                ),
                ParamSpec(
                    "initial_composition",
                    "string",
                    label="Initial composition",
                    default="O2: 0.233, N2: 0.767",
                    pattern=COMPOSITION_PATTERN,
                    doc="Species engine only: the mixture the domain starts with, as "
                    "'SPECIES: fraction' pairs; they must sum to 1.",
                ),
                ParamSpec(
                    "initial_temperature",
                    "quantity",
                    label="Initial temperature",
                    dimension="temperature",
                    default=0.0,
                    doc="With energy on: the temperature the domain starts at, for the species "
                    "engine always and for the others with starting fields values; zero takes the "
                    "material's reference temperature. A flame needs a hot start or a hot inlet "
                    "to ignite. A region's own start_temperature goes before it.",
                ),
                ParamSpec(
                    "transient",
                    "bool",
                    label="Transient simulation",
                    default=False,
                    doc="Advance physical time; required for LES, DES and scale-adaptive models.",
                ),
                ParamSpec(
                    "delta_t",
                    "quantity",
                    label="Time step",
                    dimension="time",
                    default=0.001,
                    validate=_positive_solver_value,
                ),
                ParamSpec(
                    "end_time",
                    "quantity",
                    label="End time",
                    dimension="time",
                    default=1.0,
                    validate=_positive_solver_value,
                ),
                ParamSpec(
                    "adjustable_time_step",
                    "bool",
                    label="Adaptive time step",
                    default=False,
                    doc="Transient only: let the time step change to keep the Courant number "
                    "under Max Courant, starting from Time step.",
                ),
                ParamSpec(
                    "max_courant",
                    "number",
                    label="Max Courant",
                    default=1.0,
                    validate=_positive_solver_value,
                    doc="The largest Courant number the adaptive time step allows (maxCo). "
                    "About 1 for PIMPLE with an implicit scheme; below 1 for LES accuracy.",
                ),
                ParamSpec(
                    "max_surface_courant",
                    "number",
                    label="Max Courant at the surface",
                    default=0.5,
                    validate=_positive_solver_value,
                    doc="Two fluids with a free surface only: the largest Courant number the "
                    "adaptive time step allows in the cells near the surface (maxAlphaCo). Lower "
                    "keeps the surface sharper and takes more steps.",
                ),
                ParamSpec(
                    "write_time",
                    "quantity",
                    label="Write every (time)",
                    dimension="time",
                    default=0.0,
                    doc="Transient only: write the fields every this much physical time. Zero "
                    "writes every 'Write every' time steps instead.",
                ),
                ParamSpec(
                    "time_average",
                    "bool",
                    label="Time-averaged fields",
                    default=False,
                    doc="Transient only: also write the time averages UMean and pMean (plus kMean "
                    "or nutMean for a turbulence model), averaged from Average from.",
                ),
                ParamSpec(
                    "average_start",
                    "quantity",
                    label="Average from",
                    dimension="time",
                    default=0.0,
                    doc="The physical time the averaging starts at, after the start-up transient.",
                ),
                ParamSpec(
                    "initial_fields",
                    "enum",
                    label="Starting fields",
                    default="automatic",
                    choices=INITIAL_FIELDS,
                    doc="What the solve starts from. automatic: the start measured best for the "
                    "case: potential flow for a steady of14.incompressibleFluid run with a given "
                    "flow in and a pressure outlet; for steady natural convection in a closed "
                    "space (of14.fluid, Boussinesq) 50 iterations of a fluid 100 times as viscous "
                    "first, without which it can blow up; at rest otherwise. rest: no flow, zero "
                    "gauge pressure. inlets: the inlets' mean velocity and temperature and the "
                    "outlets' mean pressure, everywhere, which can blow up in a duct that turns. "
                    "values: the start_velocity_*, start_pressure and "
                    "initial_temperature given here. potential: the frictionless flow through the "
                    "openings, solved first with OpenFOAM's potentialFoam "
                    "(of14.incompressibleFluid only). coarse: the fields of a quick run that "
                    "Stokes makes first with cells twice as large; can save time on a large "
                    "steady run whose flow turns or separates, and costs time on a straight "
                    "duct. A steady run reaches "
                    "the same answer from "
                    "any of them; a closer one may help a hard case settle. run.start's "
                    "start_from starts from a finished run instead.",
                ),
                *(
                    ParamSpec(
                        f"start_velocity_{axis}",
                        "quantity",
                        label=f"Starting velocity {axis}",
                        dimension="velocity",
                        default=0.0,
                        doc=f"Starting fields values: the {axis} component of the velocity "
                        "everywhere.",
                    )
                    for axis in ("x", "y", "z")
                ),
                ParamSpec(
                    "start_pressure",
                    "quantity",
                    label="Starting pressure",
                    dimension="pressure",
                    default=0.0,
                    doc="Starting fields values: the gauge pressure everywhere.",
                ),
                ParamSpec(
                    "initial_velocity",
                    "quantity",
                    label="Initial turbulence reference speed",
                    dimension="velocity",
                    default=1.0,
                    validate=_positive_solver_value,
                ),
                ParamSpec(
                    "initial_intensity",
                    "number",
                    label="Initial turbulence intensity",
                    default=0.05,
                    validate=_positive_solver_value,
                ),
                ParamSpec(
                    "initial_length_scale",
                    "quantity",
                    label="Initial turbulence length scale",
                    dimension="length",
                    default=0.01,
                    validate=_positive_solver_value,
                ),
                ParamSpec(
                    "initial_viscosity_ratio",
                    "number",
                    label="Initial turbulent viscosity ratio",
                    default=10.0,
                    validate=_positive_solver_value,
                ),
                ParamSpec(
                    "gravity",
                    "array",
                    label="Gravity",
                    dimension="acceleration",
                    default=[0.0, 0.0, 0.0],
                    doc="The gravity vector, written to constant/g. Only with the energy equation "
                    "on, whose buoyancy term needs it, or with two fluids and a free surface, "
                    "which always need it; the flow alone does not read it.",
                ),
                ParamSpec(
                    "operating_pressure",
                    "quantity",
                    label="Operating pressure",
                    dimension="pressure",
                    default=101325.0,
                    doc="The reference pressure, written to constant/pRef. Only with the energy "
                    "equation on, where the density depends on the absolute pressure.",
                ),
                ParamSpec(
                    "iterations",
                    "int",
                    label="Iterations",
                    default=500,
                    doc="The most iterations the solver may take (endTime for a steady run).",
                ),
                ParamSpec(
                    "write_interval",
                    "int",
                    label="Write every",
                    default=50,
                    doc="Write a time directory every this many iterations.",
                ),
                ParamSpec(
                    "residual_target",
                    "number",
                    label="Residual target",
                    default=1e-3,
                    doc="Stop when every field's initial residual falls below this. Positive, "
                    "checked by solve.configure rather than by the schema.",
                ),
                ParamSpec(
                    "stop_rule",
                    "enum",
                    label="Stop when",
                    default="any",
                    choices=("any", "all", "watched"),
                    hidden=True,
                    doc="With monitors that may stop the run: any ends it at the residual target "
                    "or at the first monitor that settles, watched at the residual target or when "
                    "every one of them has settled and the residuals stand still, all waits for "
                    "the residual target and every one of them. Without such a monitor it changes "
                    "nothing.",
                ),
                ParamSpec(
                    "relax_pressure",
                    "number",
                    label="Pressure relaxation",
                    optional=True,
                    validate=_relaxation_factor,
                    doc="Under-relaxation of the pressure field in a steady segregated run, "
                    "greater than 0 and at most 1. Empty: the engine's own (none for the "
                    "incompressible engine's SIMPLEC, 0.3 for of14.fluid, 0.2 on a "
                    "non-orthogonal mesh). The coupled engine does not relax pressure.",
                ),
                ParamSpec(
                    "relax_velocity",
                    "number",
                    label="Velocity relaxation",
                    optional=True,
                    validate=_relaxation_factor,
                    doc="Under-relaxation of the momentum equation in a steady segregated run. "
                    "Empty: 0.9 for the incompressible engine, 0.7 for of14.fluid (0.5 on a "
                    "non-orthogonal mesh). Lower is more stable and slower. The coupled engine "
                    "does not relax velocity.",
                ),
                ParamSpec(
                    "relax_turbulence",
                    "number",
                    label="Turbulence relaxation",
                    optional=True,
                    validate=_relaxation_factor,
                    doc="Under-relaxation of the turbulence equations (k, epsilon, omega, ...) "
                    "in a steady run. Empty: 0.9, or of14.fluid's equation value.",
                ),
                ParamSpec(
                    "relax_energy",
                    "number",
                    label="Energy relaxation",
                    optional=True,
                    validate=_relaxation_factor,
                    doc="Under-relaxation of the energy or temperature equation in a steady run "
                    "with energy on. Empty: of14.fluid's equation value, and 1 (none) for the "
                    "coupled engine, whose temperature equation is linear once the flow is "
                    "solved.",
                ),
                ParamSpec(
                    "pressure_solver",
                    "enum",
                    label="Pressure solver",
                    default="cpu",
                    choices=PRESSURE_SOLVERS,
                    doc="Where a foamRun engine (of14.incompressibleFluid, of14.fluid) solves its "
                    "pressure equation: cpu (GAMG, the default), gpu (NVIDIA AmgX) or gpu_amg "
                    "(FoamWin's own gpuAMG, symmetric equations only). Both GPU solvers need "
                    "FoamWin's bin/amgx and the CUDA 12 runtime; with FoamWin v14.0.0-win.17 or "
                    "later they run on any number of cores (the ranks gather to one GPU) and read "
                    "cyclic patches, older installs run AmgX on one core without cyclic patches. "
                    "They pay on meshes of about a million cells and up: at 1-1.7M cells gpuAMG "
                    "was 7-34% faster per step than AmgX and twice GAMG on one core. The gpu.* "
                    "engines solve the pressure on the GPU whatever is chosen: with gpuAMG, "
                    "unless gpu asks for AmgX. The coupled engines ignore it.",
                ),
                ParamSpec(
                    "cores",
                    "int",
                    label="Cores",
                    default=1,
                    validate=validate_core_count,
                    doc="MPI processes (1 to 256). One runs serially; larger counts require MPI "
                    "on the selected host.",
                ),
                ParamSpec(
                    "bring_back",
                    "enum",
                    label="Bring back",
                    default="results",
                    choices=BRING_BACK,
                    doc="What comes home when a run on another computer has ended. results: what "
                    "Results shows, and the case stays there. latest or all: the whole OpenFOAM "
                    "case too, with its last or every saved time, into the project's "
                    "brought-back folder; a cloud machine is destroyed with what was not "
                    "fetched. A run on this computer ignores it.",
                ),
                ParamSpec(
                    "adjoint_objective",
                    "enum",
                    label="Adjoint objective",
                    default="pressure_loss",
                    choices=("pressure_loss", "flow_split"),
                    hidden=True,
                    doc="The adjoint engine only: the objective its adjoint is the derivative of. "
                    "pressure_loss runs Foundation's adjointShapeOptimisationFoam; flow_split runs "
                    "adjointFoam (installed separately) with equal shares of the flow.",
                ),
                ParamSpec(
                    "adjoint_outlets",
                    "json",
                    label="Adjoint outlets",
                    default=[],
                    max_bytes=8192,
                    validate=_outlet_names,
                    hidden=True,
                    doc="The adjoint engine's flow split only: the pressure outlets that share "
                    "the flow, by boundary name; empty means every pressure outlet.",
                ),
                ParamSpec(
                    "slice_origin",
                    "array",
                    label="Slice origin",
                    dimension="length",
                    default=[],
                    doc="The slice plane's origin in metres; empty means the centre of the "
                    "mesh's bounding box.",
                ),
                ParamSpec(
                    "slice_normal",
                    "array",
                    label="Slice normal",
                    default=[0.0, 0.0, 1.0],
                    doc="The slice plane's normal; dimensionless, so a plain array.",
                ),
            ),
            doc="The solver, the turbulence model and the run controls. One node, "
            "`/solver/settings`.",
        ),
    )


def register_engine_types(target: NodeTypeRegistry) -> None:
    """Register the solver node type (idempotent, like the other built-in types)."""
    for spec in solver_specs():
        target.register(spec, replace=True)


def settings_summary(node: Any) -> dict[str, Any]:
    """A settings node as a plain dict, for a command result or an event."""
    return {
        name: node.params.get(name)
        for name in (
            "engine",
            "host",
            "turbulence",
            "energy",
            "density_model",
            "molar_mass",
            "radiation",
            *RADIATION_PARAMS,
            *SPECIES_PARAMS,
            "transient",
            "delta_t",
            "end_time",
            "initial_fields",
            "start_velocity_x",
            "start_velocity_y",
            "start_velocity_z",
            "start_pressure",
            "initial_velocity",
            "initial_intensity",
            "initial_length_scale",
            "initial_viscosity_ratio",
            "gravity",
            "operating_pressure",
            "iterations",
            "write_interval",
            "residual_target",
            "stop_rule",
            *RELAXATION_PARAMS,
            "pressure_solver",
            "cores",
            "bring_back",
            "adjoint_objective",
            "adjoint_outlets",
            "slice_origin",
            "slice_normal",
        )
    }
