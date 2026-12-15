"""The five strain-rate viscosity laws, solved in a plane channel by real OpenFOAM (ADR-0018).

    STOKES_FOAMWIN_ENV=<of14-env.ps1> STOKES_ENGINE_TESTS=1 PYTHONPATH=.;agent \\
        python -m pytest -q tests/engine/test_non_newtonian_channel_engine.py

Developed flow between plates a gap H apart: the shear stress is ``G |y|`` (G the pressure gradient,
y from the mid-plane) whatever the fluid, so the law alone gives the strain rate at every height and
its integral the profile. That reference is computed here from **our own evaluators**, which is what
makes the test check three things at once: the formulas `material.evaluate` plots, the keys the
writer gives the solver, and their units (kinematic). For the power law the closed form is checked
too: ``u_max / U = (2n + 1) / (n + 1)`` and ``G = (K / h) (U (2n + 1) / (n h))^n``, h = H / 2.

3,200 cells a case, one core, about ten seconds each.
"""

from __future__ import annotations

import dataclasses
import os
import re
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from numpy.typing import NDArray

from stokes.compile.snapshot import PatchCondition, SolveSnapshot
from stokes.physics.materials.evaluate import Definition, State, evaluate_one
from stokes.run.executors import case_for
from stokes.run.viscosity import law_of

pytestmark = [pytest.mark.engine, pytest.mark.slow]

RHO, SPEED, GAP, LENGTH = 1000.0, 0.05, 0.01, 0.1
#: High, so the temperature profile develops within the channel (Peclet number 33 on 2 H).
KAPPA = 120.0
NX, NY = 80, 40
F64 = NDArray[np.float64]

LAWS: dict[str, dict[str, float]] = {
    "shear_power_law": {
        "consistency": 0.1,
        "exponent": 0.5,
        "viscosity_min": 1e-5,
        "viscosity_max": 1.0,
    },
    "carreau": {
        "value": 0.1,
        "viscosity_infinite": 1e-3,
        "time_constant": 1.0,
        "exponent": 0.4,
        "transition_exponent": 2.0,
    },
    "cross": {"value": 0.1, "viscosity_infinite": 1e-3, "time_constant": 0.2, "exponent": 0.8},
    "herschel_bulkley": {"value": 5.0, "yield_stress": 0.5, "consistency": 0.1, "exponent": 0.6},
    "casson": {
        "consistency": 0.01,
        "yield_stress": 0.5,
        "viscosity_min": 1e-3,
        "viscosity_max": 5.0,
    },
}


def _viscosity(law: str, values: dict[str, float], rate: F64) -> F64:
    t = np.full_like(rate, 300.0)
    return evaluate_one(
        Definition("viscosity", law, values),
        State("fluid"),
        t,
        np.full_like(rate, 101325.0),
        strain_rate=rate,
    )


def _reference(law: str, values: dict[str, float], y: F64) -> tuple[float, F64]:
    """The pressure gradient (Pa/m) and the speeds at heights ``y`` from the mid-plane."""
    half = GAP / 2
    rates = np.concatenate(([0.0], np.geomspace(1e-6, 1e5, 40001)))
    stresses = _viscosity(law, values, rates) * rates
    fine = np.linspace(0.0, half, 20001)

    def profile(gradient: float) -> F64:
        shear = np.interp(gradient * fine, stresses, rates)
        steps = 0.5 * (shear[1:] + shear[:-1]) * np.diff(fine)
        below = np.concatenate(([0.0], np.cumsum(steps)))
        return below[-1] - below

    low, high = 1e-6, 1e6
    for _ in range(200):
        middle = (low * high) ** 0.5
        mean = float(np.trapezoid(profile(middle), fine)) / half
        low, high = (middle, high) if mean < SPEED else (low, middle)
    return low, np.interp(np.abs(y), fine, profile(low))


def _block_mesh() -> str:
    points = [
        (x, y, z) for z in (0, 0.001) for x, y in ((0, 0), (LENGTH, 0), (LENGTH, GAP), (0, GAP))
    ]
    vertices = "\n".join(f"({x} {y} {z})" for x, y, z in points)
    return f"""FoamFile {{ format ascii; class dictionary; object blockMeshDict; }}
scale 1;
vertices ({vertices});
blocks ( hex (0 1 2 3 4 5 6 7) ({NX} {NY} 1) simpleGrading (1 1 1) );
boundary
(
    inlet {{ type patch; faces ((0 4 7 3)); }}
    outlet {{ type patch; faces ((1 5 6 2)); }}
    walls {{ type wall; faces ((0 1 5 4) (3 7 6 2)); }}
    frontAndBack {{ type empty; faces ((0 3 2 1) (4 5 6 7)); }}
);
"""


def _snapshot(
    law: str, values: dict[str, float], *, energy: bool, flux: float = 0.0
) -> SolveSnapshot:
    rest = float(_viscosity(law, values, np.zeros(1))[0])
    thermal = {"thermal": "fixedValue", "temperature": 300.0} if energy else {}
    return SolveSnapshot(
        settings_id="s",
        engine="of14.fluid" if energy else "of14.incompressibleFluid",
        turbulence="laminar",
        iterations=3000,
        write_interval=3000,
        residual_target=1e-6,
        nu=rest / RHO,
        rho=RHO,
        energy=energy,
        mu=rest if energy else 0.0,
        cp=4000.0 if energy else 0.0,
        kappa=KAPPA if energy else 0.0,
        viscosity_law=law_of(law, values, RHO),
        patches=(
            PatchCondition("inlet", "patch", "velocity_inlet", velocity=(SPEED, 0, 0), **thermal),
            PatchCondition(
                "outlet",
                "patch",
                "pressure_outlet",
                pressure=0.0,
                **({"thermal": "inletOutlet", "temperature": 300.0} if energy else {}),
            ),
            PatchCondition(
                "walls",
                "wall",
                "wall",
                **({"thermal": "heatFlux", "heat_flux": flux} if energy else {}),
            ),
            PatchCondition("frontAndBack", "empty", "empty"),
        ),
    )


def _internal(path: Path, width: int) -> F64:
    body = path.read_text().split("internalField", 1)[1].split("boundaryField", 1)[0]
    numbers = re.findall(r"-?\d+\.?\d*(?:[eE][-+]?\d+)?", body.split("(", 1)[1])
    return np.array(numbers, dtype=np.float64)[: NX * NY * width].reshape(NX * NY, width)


def _solve(case: Path, snap: SolveSnapshot) -> tuple[F64, F64]:
    """The x-velocity and the pressure (Pa) as (NY, NX) arrays."""
    from stokes_agent.engine_env import get_env
    from stokes_agent.lint import lint_text

    files, steps = case_for(snap)
    for rel, text in files.items():
        assert not lint_text(rel, text), rel
        (case / rel).parent.mkdir(parents=True, exist_ok=True)
        (case / rel).write_text(text)
    (case / "system" / "blockMeshDict").write_text(_block_mesh())
    env = get_env(None).env
    solve = [str(part) for part in steps[-1]["argv"]]
    if snap.energy and os.name == "nt":
        # What the agent adds itself for `externalTemperature` (`jobs.COUPLED_THERMO_LIBRARY`).
        from stokes_agent.jobs import COUPLED_THERMO_LIBRARY

        solve += ["-libs", f'("{COUPLED_THERMO_LIBRARY}")']
    for argv in (["blockMesh"], solve):
        exe = shutil.which(argv[0], path=env.get("PATH"))
        assert exe, argv[0]
        run = subprocess.run(
            [exe, *argv[1:]],
            cwd=case,
            env=dict(env),
            capture_output=True,
            text=True,
            timeout=900,
            check=False,
        )
        assert run.returncode == 0, (run.stdout + run.stderr)[-3000:]
    latest = max(
        (d for d in case.iterdir() if re.fullmatch(r"\d+", d.name)), key=lambda d: int(d.name)
    )
    assert int(latest.name) > 0
    scale = 1.0 if snap.energy else RHO
    speed = _internal(latest / "U", 3)[:, 0].reshape(NY, NX)
    return speed, scale * _internal(latest / "p", 1)[:, 0].reshape(NY, NX)


def _check(tmp_path: Path, law: str, values: dict[str, float], *, energy: bool = False) -> None:
    speed, pressure = _solve(tmp_path, _snapshot(law, values, energy=energy))
    x = (np.arange(NX) + 0.5) * LENGTH / NX
    y = (np.arange(NY) + 0.5) * GAP / NY - GAP / 2
    window = (x > 0.06) & (x < 0.09)
    gradient = -float(np.polyfit(x[window], pressure.mean(axis=0)[window], 1)[0])
    expected, profile = _reference(law, values, y)
    solved = speed[:, window].mean(axis=1)
    worst = float(np.abs(solved - profile).max() / SPEED)
    print(
        f"{law}{' +energy' if energy else ''}: dp/dx {gradient:.4g} against {expected:.4g} Pa/m "
        f"({gradient / expected - 1:+.2%}); profile within {worst:.2%} of the mean speed"
    )
    assert gradient == pytest.approx(expected, rel=0.02)
    assert worst < 0.02


@pytest.mark.parametrize("law", list(LAWS))
def test_the_channel_follows_the_law(tmp_path: Path, law: str) -> None:
    _check(tmp_path, law, LAWS[law])


def test_the_power_law_reference_is_the_closed_form() -> None:
    values = {**LAWS["shear_power_law"], "viscosity_max": 1e6, "viscosity_min": 0.0}
    n, k, half = values["exponent"], values["consistency"], GAP / 2
    gradient, profile = _reference("shear_power_law", values, np.zeros(1))
    assert gradient == pytest.approx(k / half * (SPEED * (2 * n + 1) / (n * half)) ** n, rel=1e-4)
    assert profile[0] == pytest.approx(SPEED * (2 * n + 1) / (n + 1), rel=1e-4)


def test_the_energy_path_takes_the_law(tmp_path: Path) -> None:
    """`of14.fluid`, isothermal: the same channel, so the same profile."""
    _check(tmp_path, "shear_power_law", LAWS["shear_power_law"], energy=True)


def test_the_heat_transfer_is_the_power_law_profiles(tmp_path: Path) -> None:
    """A uniform heat flux on both walls: the Nusselt number on 2 H of the developed profile.

    ``T'' = u T_x / alpha`` with the power-law speeds, integrated twice; it gives the textbook
    140/17 = 8.235 for a Newtonian fluid, asserted first. This holds the conductivity: the law
    replaces the viscosity only, though the thermo is written as a Prandtl number of `mu`."""
    fine = np.linspace(0.0, GAP / 2, 20001)

    def nusselt(speeds: F64) -> float:
        def cumulative(f: F64) -> F64:
            return np.concatenate(([0.0], np.cumsum(0.5 * (f[1:] + f[:-1]) * np.diff(fine))))

        rise = cumulative(cumulative(speeds))  # T with alpha / T_x = 1
        flux = cumulative(speeds)[-1]
        bulk = float(np.trapezoid(speeds * rise, fine) / np.trapezoid(speeds, fine))
        return float(flux * 2 * GAP / (rise[-1] - bulk))

    assert nusselt(1.0 - (2 * fine / GAP) ** 2) == pytest.approx(140 / 17, rel=1e-3)
    values = LAWS["shear_power_law"]
    expected = nusselt(_reference("shear_power_law", values, fine)[1])
    flux = 1e4
    speed, _ = _solve(tmp_path, _snapshot("shear_power_law", values, energy=True, flux=flux))
    latest = max((d for d in tmp_path.iterdir() if d.name.isdigit()), key=lambda d: int(d.name))
    kelvin = _internal(latest / "T", 1)[:, 0].reshape(NY, NX)
    at = int(0.08 / LENGTH * NX)
    bulk = float((speed[:, at] * kelvin[:, at]).sum() / speed[:, at].sum())
    wall = float(kelvin[[0, -1], at].mean()) + flux * (GAP / NY / 2) / KAPPA
    solved = flux * 2 * GAP / (KAPPA * (wall - bulk))
    print(f"Nu {solved:.3f} against {expected:.3f} ({solved / expected - 1:+.2%})")
    assert solved == pytest.approx(expected, rel=0.02)


def test_a_constant_viscosity_is_unchanged() -> None:
    snap = dataclasses.replace(
        _snapshot("carreau", LAWS["carreau"], energy=False), viscosity_law=None
    )
    assert "generalisedNewtonian" not in case_for(snap)[0]["constant/momentumTransport"]
