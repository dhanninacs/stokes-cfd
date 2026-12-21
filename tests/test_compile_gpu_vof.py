"""The gpu.vof engine (ADR-0062 M4): the free-surface writer's case for gpuVoFFoam, with no
non-orthogonal correction, and a refusal by name for everything outside that program's support
matrix. The case is checked against what the program's start-up refuses; one such case was
run against foamRun by hand (ADR-0062, the M4 addendum)."""

from __future__ import annotations

import dataclasses
import math
from typing import Any

import pytest

from stokes.compile.errors import CompileUnsupported
from stokes.compile.of14 import gpu_vof
from stokes.compile.snapshot import PatchCondition, SolveSnapshot
from stokes.compile.two_phase import ENGINES, GPU_ENGINE
from stokes.engines.catalogue import engine
from stokes.run import phase_volume
from stokes.run.executors import case_for, executor_for
from tests.test_free_surface import tank

OPEN_TOP = PatchCondition("top", "patch", "pressure_outlet", pressure=0.0, phase_fraction=0.0)
WALLS = PatchCondition("walls", "wall", "wall")


def dam(*patches: PatchCondition, **changes: Any) -> SolveSnapshot:
    """A tank with an open top on an orthogonal mesh: the dam break gpuVoFFoam was checked on."""
    held = patches or (OPEN_TOP, WALLS)
    openings = tuple(c.name for c in held if c.kind.startswith("pressure"))
    base = dataclasses.replace(
        tank(), engine=GPU_ENGINE, orthogonal=True, patches=held, monitor_patches=openings
    )
    plain = dataclasses.replace(base, user_monitors=(), **changes)
    return phase_volume.with_phase_monitors(plain)


def test_it_runs_gpu_vof_foam_after_the_fill() -> None:
    files, steps = case_for(dam())
    assert [step["name"] for step in steps] == ["fill", "solve", "user_monitors"]
    assert steps[0]["argv"] == ["setFields"]
    assert steps[1]["argv"] == ["gpuVoFFoam"] and steps[1]["parse"] == "foamRun"
    assert "solver          incompressibleVoF;" in files["system/controlDict"]
    assert GPU_ENGINE in ENGINES and executor_for(GPU_ENGINE) is not None


def test_there_is_no_non_orthogonal_correction() -> None:
    files = case_for(dam())[0]
    schemes, solution = files["system/fvSchemes"], files["system/fvSolution"]
    assert "default         Gauss linear uncorrected;" in schemes
    assert "default         uncorrected;" in schemes
    assert "nNonOrthogonalCorrectors 0;" in solution
    # everything else is the free-surface writer's own case
    own = case_for(dam(engine="of14.incompressibleVoF"))[0]
    assert "Gauss linear corrected" in own["system/fvSchemes"]
    assert {name for name in files if files[name] != own.get(name)} == {
        "system/fvSchemes",
        "system/fvSolution",
        "system/controlDict",  # the user's monitors leave it: read after the run
        "system/user_monitors",
    }


def test_the_solver_settings_are_inside_its_matrix() -> None:
    files = case_for(dam())[0]
    solution, schemes = files["system/fvSolution"], files["system/fvSchemes"]
    assert "momentumPredictor no;" in solution and "nOuterCorrectors 1;" in solution
    assert "nCorrectors     3;" in solution and "nSubCycles      1;" in solution
    assert "MULESCorr       yes;" in solution
    assert "Gauss interfaceCompression vanLeer 1;" in schemes
    assert "div(rhoPhi,U)   Gauss linearUpwind grad(U);" in schemes
    assert "cellLimited" not in schemes
    assert "laminar" in files["constant/momentumTransport"]


def test_the_pressure_solver_is_always_said() -> None:
    """gpuAMG by default, as the program's own transient default; `gpu` asks for AmgX."""
    plain = case_for(dam())[0]["system/fvSolution"]
    assert plain.count("gpuAMG          yes;") == 2
    assert case_for(dam(pressure_solver="gpu_amg"))[0]["system/fvSolution"] == plain
    amgx = case_for(dam(pressure_solver="gpu"))[0]["system/fvSolution"]
    assert amgx.count("gpuAMG          no;") == 2 and "gpuAMG          yes;" not in amgx
    # the CPU engine still solves its pressure on the CPU and says so
    with pytest.raises(CompileUnsupported, match="pressure on the CPU"):
        case_for(dam(engine="of14.incompressibleVoF", pressure_solver="gpu"))


def test_openings_and_walls_are_the_conditions_it_reads() -> None:
    files = case_for(dam())[0]
    assert "pressureInletOutletVelocity" in files["0/U"] and "noSlip" in files["0/U"]
    assert "tangentialVelocity" not in files["0/U"]
    assert "prghTotalPressure" in files["0/p_rgh"] and "fixedFluxPressure" in files["0/p_rgh"]
    assert "psi" not in files["0/p_rgh"]
    assert "inletOutlet" in files["0/alpha.heavy"] and "zeroGradient" in files["0/alpha.heavy"]


def test_a_closed_tank_pins_its_pressure() -> None:
    solution = case_for(dam(WALLS))[0]["system/fvSolution"]
    assert "pRefCell        0;" in solution and "pRefValue       0;" in solution


def test_a_two_dimensional_case_keeps_its_empty_patches() -> None:
    sides = PatchCondition("frontAndBack", "empty", "empty")
    files = case_for(dam(OPEN_TOP, WALLS, sides))[0]
    assert "empty" in files["0/U"] and "empty" in files["0/alpha.heavy"]


@pytest.mark.parametrize(
    ("change", "words"),
    [
        ({"cores": 4}, "one process"),
        ({"orthogonal": False}, "measured orthogonal"),
        ({"average": True}, "time average"),
        ({"transient": False}, "always transient"),
        ({"turbulence": "kEpsilon"}, "laminar only"),
        ({"energy": True}, "no temperature"),
    ],
)
def test_what_it_does_not_implement_is_refused(change: dict[str, Any], words: str) -> None:
    with pytest.raises(CompileUnsupported, match=words):
        case_for(dam(**change))


@pytest.mark.parametrize(
    ("patch", "words"),
    [
        (
            PatchCondition(
                "in", "patch", "velocity_inlet", velocity=(0.1, 0.0, 0.0), phase_fraction=1.0
            ),
            "velocity inlet",
        ),
        (PatchCondition("lid", "wall", "slip_wall"), "slip wall"),
        (PatchCondition("mid", "symmetry", "symmetry"), "symmetry"),
        (PatchCondition("axis", "wedge", "wedge"), "wedge"),
        (PatchCondition("lid", "wall", "wall", contact_angle=math.radians(45)), "contact angle"),
        (PatchCondition("lid", "wall", "wall", wall_velocity=(1.0, 0.0, 0.0)), "moving wall"),
        (PatchCondition("lid", "cyclic", "wall"), "cyclic"),
    ],
)
def test_a_boundary_outside_its_matrix_is_refused_by_name(
    patch: PatchCondition, words: str
) -> None:
    with pytest.raises(CompileUnsupported, match=words) as caught:
        case_for(dam(OPEN_TOP, WALLS, patch))
    assert str(caught.value).startswith("gpuVoFFoam ")
    assert caught.value.details["engine"] == "gpu.vof" and patch.name in str(caught.value)


def test_a_pressure_inlet_is_an_opening_like_any_other() -> None:
    feed = PatchCondition(
        "feed", "patch", "pressure_inlet", total_pressure=50.0, phase_fraction=1.0
    )
    files = case_for(dam(OPEN_TOP, WALLS, feed))[0]
    assert files["0/p_rgh"].count("prghTotalPressure") == 2


def test_a_right_angle_at_a_wall_is_no_contact_angle() -> None:
    square = PatchCondition("floor", "wall", "wall", contact_angle=math.pi / 2)
    assert "contactAngle" not in case_for(dam(OPEN_TOP, WALLS, square))[0]["0/alpha.heavy"]


def test_the_agent_takes_the_case_and_reads_it_as_the_free_surface_engines() -> None:
    from stokes_agent.extract import FREE_SURFACE_ENGINE, engine_of_steps, fields_for
    from stokes_agent.flags import ALLOWED_FLAGS
    from stokes_agent.jobs import ALLOWED_UTILITIES
    from stokes_agent.lint import lint_text

    files, steps = case_for(dam())
    for name, text in files.items():
        assert not lint_text(name, text), name
    assert "gpuVoFFoam" in ALLOWED_UTILITIES and ALLOWED_FLAGS["gpuVoFFoam"] == {}
    assert engine_of_steps(steps) == FREE_SURFACE_ENGINE
    assert "alpha.heavy" in fields_for(engine_of_steps(steps))


def test_the_catalogue_offers_what_the_writer_takes() -> None:
    spec = engine("gpu.vof")
    assert spec.built and spec.turbulence == ("laminar",)
    assert spec.kinds == gpu_vof.KINDS
    assert "velocity_inlet" not in spec.kinds and "symmetry" not in spec.kinds
    assert "experimental" in spec.label and "one small case only" in spec.why
