"""Foundation 14 case writer for two immiscible fluids with a free surface (ADR-0059).

The same case runs on one GPU with gpuVoFFoam as the `gpu.vof` engine (ADR-0062 M4): `gpu_vof` has
what that program refuses and the entries its case differs in.

`foamRun -solver incompressibleVoF`: one velocity and one pressure for both fluids, and the volume
fraction `alpha.heavy` of the heavier one, carried with an interface-compression scheme (the
volume-of-fluid method). Transient and laminar, both densities constant, no energy. What the case
cannot be, and how the fluid is put where it starts, are `vof_setup`'s.

**Keywords, and where they were read** (OpenFOAM-14 on github.com/OpenFOAM/OpenFOAM-14, 2026-12):

* `tutorials/incompressibleVoF/damBreakLaminar`: `phaseProperties` (`phases`, `sigma`),
  `physicalProperties.<phase>` (`viscosityModel constant; nu; rho`), `g`, `maxCo`, `maxAlphaCo`,
  `div(rhoPhi,U)`, `div(phi,alpha) Gauss interfaceCompression vanLeer 1`, the alpha solver's
  `nCorrectors`, `nSubCycles`, `MULESCorr` and `MULES { nIter; tolerance; }`, `pcorr`, `p_rgh`,
  `momentumPredictor no`, and its walls (`fixedFluxPressure`) and open top (`prghTotalPressure`,
  `pressureInletOutletVelocity`, `inletOutlet` for alpha).
* `tutorials/incompressibleVoF/weirOverflow` (an inlet: `fixedFluxPressure` is written here for its
  `zeroGradient`, which ignores the body force at the face) and `capillaryRise` (`contactAngle` with
  `theta0` and `limit gradient`).
* `maxAlphaCo` is looked up without a default (`VoFSolver::maxDeltaT`), so it is always written.

**The fill is a step of its own.** `0/alpha.heavy` is written uniform and `setFields` (no
arguments) sets the cells whose centre is inside the shape, before any decomposition.

**Pressures.** `p_rgh = p - rho g.h` is the solved one; `p` is written in pascals, gauge. An
opening holds the **static** pressure given while the flow leaves and the **total** one where it
comes back in (`prghTotalPressure`), on every face whatever its height.
"""

from __future__ import annotations

import math
from typing import Any

from stokes.compile import monitors as user_monitors
from stokes.compile.foam import Dict, Entry, FuncInclude, Raw, Tuple_, Word, render_file
from stokes.compile.parallel import (
    decompose_par_dict,
    decompose_step,
    reconstruct_fields_step,
    written_times,
)
from stokes.compile.snapshot import (
    CONSTRAINT_KINDS,
    PatchCondition,
    SolveSnapshot,
    laplacian_scheme,
    sn_grad_scheme,
)
from stokes.compile.two_phase import ALPHA, ENGINE, HEAVY, LIGHT, TwoPhaseCase

from . import gpu_vof, start_velocity
from .boundaries import closed, velocity_field
from .control import average_function, purge_write, stop_function, transient_write
from .vof_setup import (
    FILL_SURFACE,
    PRESSURE_KINDS,
    case_of,
    inflow_density,
    outside_value,
    set_fields_dict,
    validate,
)

__all__ = ["ENGINE", "FILL_STEP", "SOLVER", "WRITER_VERSION", "steps", "without_fill", "write"]

WRITER_VERSION = "of14-vof/1"
SOLVER = "incompressibleVoF"
FILL_STEP = "fill"


def write(snap: SolveSnapshot) -> dict[str, str]:
    """The case files. Raises `CompileUnsupported` or `CompileInvalid`, naming what is wrong."""
    case = case_of(snap)
    validate(snap)
    start = snap.initial.pressure if snap.initial is not None else 0.0
    files = {
        f"system/{name}": render_file(name, body, location="system")
        for name, body in (
            ("controlDict", _control_dict(snap, case)),
            ("fvSchemes", _fv_schemes(snap)),
            ("fvSolution", _fv_solution(snap)),
            ("setFieldsDict", set_fields_dict(case)),
        )
    }
    files.update(
        {
            f"constant/{name}": render_file(name, body, location="constant")
            for name, body in (
                (
                    "phaseProperties",
                    Dict((Entry("phases", Raw(f"({HEAVY} {LIGHT})")), Entry("sigma", case.sigma))),
                ),
                (f"physicalProperties.{HEAVY}", _phase(case.heavy.rho, case.heavy.mu)),
                (f"physicalProperties.{LIGHT}", _phase(case.light.rho, case.light.mu)),
                ("momentumTransport", Dict((Entry("simulationType", Word("laminar")),))),
            )
        }
    )
    files["constant/g"] = render_file(
        "g",
        Dict(
            (
                Entry("dimensions", Raw("[0 1 -2 0 0 0 0]")),
                Entry("value", Tuple_(tuple(float(v) for v in case.gravity))),
            )
        ),
        cls="uniformDimensionedVectorField",
        location="constant",
    )
    scalar, vector = "volScalarField", "volVectorField"
    for name, cls, dims, internal, field in (
        (ALPHA, scalar, "[0 0 0 0 0 0 0]", _uniform(outside_value(case.fill)), _alpha),
        (
            "U",
            vector,
            "[0 1 -1 0 0 0 0]",
            start_velocity(snap),
            lambda c: velocity_field(c, inflow_density(case, c)),
        ),
        ("p_rgh", scalar, "[1 -1 -2 0 0 0 0]", _uniform(start), _p_rgh),
    ):
        body = Dict(
            (
                Entry("dimensions", Raw(dims)),
                Entry("internalField", internal),
                Entry("boundaryField", Dict(tuple(Entry(c.name, field(c)) for c in snap.patches))),
            )
        )
        files[f"0/{name}"] = render_file(name, body, cls=cls, location="0")
    if case.fill.shape == "body":
        files[FILL_SURFACE] = case.fill.surface
    if snap.cores > 1:
        files["system/decomposeParDict"] = decompose_par_dict(snap.cores)
    return files


def steps(snap: SolveSnapshot) -> list[dict[str, Any]]:
    """Fill, decompose above one rank, solve, reconstruct."""
    validate(snap)
    run: list[dict[str, Any]] = [{"name": FILL_STEP, "argv": ["setFields"], "timeout_s": 3600}]
    if snap.cores > 1:
        run.append(decompose_step())
    run.append(
        {
            "name": "solve",
            # gpuVoFFoam reads the solver from controlDict, as foamRun does (ADR-0062 M4).
            "argv": [gpu_vof.APPLICATION]
            if gpu_vof.on_gpu_vof(snap)
            else ["foamRun", "-solver", SOLVER],
            **({"ranks": snap.cores} if snap.cores > 1 else {}),
            # A free surface holds the step down, so a run is long for its size: the day a
            # reacting one is allowed.
            "timeout_s": 86400,
            "parse": "foamRun",
            "parse_params": {"end_time": snap.end_time},
        }
    )
    if snap.cores > 1:
        run.append(
            reconstruct_fields_step(
                written_times(
                    transient=True,
                    end_time=snap.end_time,
                    write_time=snap.write_time,
                    delta_t=snap.delta_t,
                    write_interval=snap.write_interval,
                )
            )
        )
    return run


def without_fill(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The steps of a run that starts from another run's fields: the surface is already there, and
    `setFields` would put it back where the first run began."""
    return [step for step in steps if step["name"] != FILL_STEP]


# ---------------------------------------------------------------------- the dictionaries


def _uniform(value: float) -> Raw:
    return Raw(f"uniform {float(value)}")


def _phase(rho: float, mu: float) -> Dict:
    return Dict(
        (
            Entry("viscosityModel", Word("constant")),
            Entry("nu", float(f"{mu / rho:.12g}")),
            Entry("rho", float(rho)),
        )
    )


def _control_dict(snap: SolveSnapshot, case: TwoPhaseCase) -> Dict:
    limit = (Entry("maxDeltaT", case.max_delta_t),) if case.max_delta_t > 0 else ()
    return Dict(
        (
            Entry("solver", Word(SOLVER)),
            Entry("startFrom", Word("startTime")),
            Entry("startTime", 0),
            Entry("stopAt", Word("endTime")),
            Entry("endTime", snap.end_time),
            Entry("deltaT", snap.delta_t),
            *transient_write(snap),
            Entry("maxAlphaCo", case.max_interface_courant),
            *limit,
            Entry("purgeWrite", purge_write(snap)),
            Entry("writeFormat", Word("ascii")),
            Entry("writePrecision", 8),
            Entry("writeCompression", Word("off")),
            Entry("timeFormat", Word("general")),
            Entry("timePrecision", 6),
            Entry("runTimeModifiable", False),
            Entry(
                "functions",
                Dict(
                    (
                        stop_function(),
                        *_opening_monitors(snap),
                        *user_monitors.functions(snap),
                        *average_function(snap),
                    )
                ),
            ),
        )
    )


def _opening_monitors(snap: SolveSnapshot) -> tuple[FuncInclude, ...]:
    """The volume flow and the mean pressure of each opening, in the incompressible writer's own
    form, so the run's monitors are read from the same files."""
    return tuple(
        item
        for name in snap.monitor_patches
        for item in (
            FuncInclude(f"patchFlowRate(patch={name})", f"volumetric flow rate through {name}"),
            FuncInclude(f"patchAverage(patch={name}, fields=(p))", f"area-averaged p on {name}"),
        )
    )


def _fv_schemes(snap: SolveSnapshot) -> Dict:
    grad: tuple[Entry, ...] = (Entry("default", Raw("Gauss linear")),)
    if snap.non_orthogonal:
        grad += (Entry("grad(U)", Raw("cellLimited Gauss linear 1")),)
    # gpuVoFFoam reads no non-orthogonal correction, and runs on an orthogonal mesh only.
    on_gpu = gpu_vof.on_gpu_vof(snap)
    laplacian = gpu_vof.LAPLACIAN if on_gpu else laplacian_scheme(snap)
    sn_grad = gpu_vof.SN_GRAD if on_gpu else sn_grad_scheme(snap)
    return Dict(
        (
            Entry("ddtSchemes", Dict((Entry("default", Word("Euler")),))),
            Entry("gradSchemes", Dict(grad)),
            Entry(
                "divSchemes",
                Dict(
                    (
                        Entry("default", Word("none")),
                        Entry("div(phi,alpha)", Raw("Gauss interfaceCompression vanLeer 1")),
                        Entry("div(rhoPhi,U)", Raw("Gauss linearUpwind grad(U)")),
                        Entry("div(((rho*nuEff)*dev2(T(grad(U)))))", Raw("Gauss linear")),
                    )
                ),
            ),
            Entry("laplacianSchemes", Dict((Entry("default", Raw(laplacian)),))),
            Entry("interpolationSchemes", Dict((Entry("default", Word("linear")),))),
            Entry("snGradSchemes", Dict((Entry("default", Raw(sn_grad)),))),
        )
    )


def _pressure_solver(relative: float, *extra: Entry) -> Dict:
    return Dict(
        (
            Entry("solver", Word("GAMG")),
            Entry("smoother", Word("GaussSeidel")),
            Entry("tolerance", 1e-08),
            Entry("relTol", relative),
            *extra,
        )
    )


def _fv_solution(snap: SolveSnapshot) -> Dict:
    smooth = (Entry("solver", Word("smoothSolver")), Entry("smoother", Word("symGaussSeidel")))
    correctors = 2 if snap.non_orthogonal else 0 if snap.orthogonal else 1
    # gpuVoFFoam solves p_rgh with AmgX or its own gpuAMG and does not read the solver's name.
    gpu = (gpu_vof.gpu_amg(snap),) if gpu_vof.on_gpu_vof(snap) else ()
    pimple = [
        Entry("momentumPredictor", Word("no")),
        Entry("nOuterCorrectors", 1),
        Entry("nCorrectors", 3),
        Entry("nNonOrthogonalCorrectors", correctors),
    ]
    if closed(snap.patches):
        # No opening fixes the pressure: its level is pinned at one cell.
        pimple += [Entry("pRefCell", 0), Entry("pRefValue", 0)]
    alpha = Dict(
        (
            Entry("nCorrectors", 2),
            Entry("nSubCycles", 1),
            Entry("MULESCorr", Word("yes")),
            Entry("MULES", Dict((Entry("nIter", 10), Entry("tolerance", 1e-2)))),
            *smooth,
            Entry("tolerance", 1e-08),
            Entry("relTol", 0),
        )
    )
    solvers = (
        Entry(f'"{ALPHA}.*"', alpha),
        Entry('"pcorr.*"', _pressure_solver(0)),
        Entry("p_rgh", _pressure_solver(0.01, *gpu)),
        Entry("p_rghFinal", _pressure_solver(0, *gpu)),
        Entry('"U.*"', Dict((*smooth, Entry("tolerance", 1e-06), Entry("relTol", 0)))),
    )
    return Dict((Entry("solvers", Dict(solvers)), Entry("PIMPLE", Dict(tuple(pimple)))))


# ---------------------------------------------------------------------- 0/


def _alpha(condition: PatchCondition) -> Dict:
    """`0/alpha.heavy`: what an inlet brings in, what an opening lets back in, and how the surface
    meets a wall. A contact angle of 90 degrees is a zero gradient and is written as one."""
    if condition.kind in CONSTRAINT_KINDS:
        return Dict((Entry("type", Word(condition.patch_type)),))
    share = condition.phase_fraction
    if condition.kind in ("velocity_inlet", "mass_flow_inlet"):
        value = _uniform(1.0 if share is None else share)
        return Dict((Entry("type", Word("fixedValue")), Entry("value", value)))
    if condition.kind in PRESSURE_KINDS:
        value = _uniform(0.0 if share is None else share)
        return Dict(
            (
                Entry("type", Word("inletOutlet")),
                Entry("inletValue", value),
                Entry("value", value),
            )
        )
    angle = condition.contact_angle
    degrees = 90.0 if angle is None else math.degrees(angle)
    if abs(degrees - 90.0) < 1e-6:
        return Dict((Entry("type", Word("zeroGradient")),))
    return Dict(
        (
            Entry("type", Word("contactAngle")),
            Entry("theta0", float(f"{degrees:.10g}")),
            Entry("limit", Word("gradient")),
            Entry("value", _uniform(0.0)),
        )
    )


def _p_rgh(condition: PatchCondition) -> Dict:
    if condition.kind in CONSTRAINT_KINDS:
        return Dict((Entry("type", Word(condition.patch_type)),))
    if condition.kind in PRESSURE_KINDS:
        inlet = condition.kind == "pressure_inlet"
        given = _uniform((condition.total_pressure if inlet else condition.pressure) or 0.0)
        return Dict(
            (
                Entry("type", Word("prghTotalPressure")),
                Entry("p0", given),
                Entry("value", given),
            )
        )
    return Dict((Entry("type", Word("fixedFluxPressure")), Entry("value", _uniform(0.0))))
