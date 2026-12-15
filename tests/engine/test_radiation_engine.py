"""Thermal radiation (ADR-0058) on the installed OpenFOAM 14, against answers known beforehand.

Each case is written by the case writers, checked by the agent's lint, meshed with blockMesh and
solved with the libraries the agent loads, then read back:

- P1, a grey gas between black plates: the model's own exact flux, `sigma (T1^4 - T2^4) /
  (1 + 3 a L / 4)`, at one and at ten optical thicknesses;
- fvDOM, a transparent gas between grey plates: `sigma (T1^4 - T2^4) / (1/e1 + 1/e2 - 1)`;
- fvDOM, a square cavity with a black hot and a black cold wall and two adiabatic ones: the zone
  solution by Hottel's crossed strings, and how the number of directions closes on it;
- a heated duct with openings: what the gas gains is what the walls and the openings give;
- a solid between two gas gaps: the plates' exchange in series with conduction, which comes out
  only when both sides of each conjugate wall read the radiative flux.

    STOKES_ENGINE_TESTS=1 STOKES_FOAMWIN_ENV=<of14-env.ps1> \\
        python -m pytest -q -s tests/engine/test_radiation_engine.py
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from stokes.compile.snapshot import PatchCondition, RadiationCase, RegionCase, SolveSnapshot
from stokes.physics.radiation_numbers import (
    STEFAN_BOLTZMANN,
    p1_slab,
    plate_exchange,
    wall_gain,
)
from stokes.run.executors import case_for
from stokes.run.radiation import SAFETY

from .test_flow_conditions_engine import EMPTY, box_mesh, solve

pytestmark = [pytest.mark.engine, pytest.mark.slow]

AIR = {"nu": 1.6e-5, "rho": 1.16, "mu": 1.85e-5, "cp": 1007.0, "kappa": 0.026}


def thermal(
    patches: tuple[PatchCondition, ...], case: RadiationCase, **changes: Any
) -> SolveSnapshot:
    given: dict[str, Any] = {
        "settings_id": "n_test",
        "engine": "of14.fluid",
        "turbulence": "laminar",
        "iterations": 3000,
        "write_interval": 3000,
        "residual_target": 1e-7,
        "orthogonal": True,
        "energy": True,
        "T_ref": 300.0,
        **AIR,
    }
    return SolveSnapshot(patches=patches, radiation=case, **{**given, **changes})


def held(name: str, kelvin: float, emissivity: float = 1.0) -> PatchCondition:
    return PatchCondition(
        name, "wall", "wall", thermal="fixedValue", temperature=kelvin, emissivity=emissivity
    )


def free(name: str, hottest: float, cell: float, **values: Any) -> PatchCondition:
    """An adiabatic wall with the relaxation `stokes.run.radiation` would give it."""
    relaxed = SAFETY / (1 + wall_gain(1.0, hottest, 2 * AIR["kappa"] / cell))
    return PatchCondition(
        name, "wall", "wall", thermal="zeroGradient", radiation_relaxation=relaxed, **values
    )


def heat(case: Path, region: str = "") -> dict[str, tuple[float, float]]:
    """Each patch's last `(whole heat into the fluid, radiation into the patch)`, W."""
    out = {}
    for table in (case / "postProcessing" / region).glob("heat_*/*/surfaceFieldValue.dat"):
        row = table.read_text().splitlines()[-1].split()
        out[table.parts[-3].removeprefix("heat_")] = (float(row[1]), float(row[2]))
    return out


SLAB = {
    "xmin": ("hot", "wall"),
    "xmax": ("cold", "wall"),
    "ymin": ("sides", "empty"),
    "ymax": ("sides", "empty"),
    "zmin": ("sides", "empty"),
    "zmax": ("sides", "empty"),
}


@pytest.mark.parametrize("thickness", [1.0, 10.0])
def test_p1_between_black_plates(tmp_path: Path, thickness: float) -> None:
    """A gas that hardly conducts, 1 m between plates at 1000 and 500 K, 40 cells across."""
    case = RadiationCase("P1", absorption=thickness)
    snap = thermal((held("hot", 1000.0), held("cold", 500.0), EMPTY), case, kappa=1e-4)
    snap = replace(snap, patches=(*snap.patches[:2], replace(EMPTY, name="sides")))
    solve(snap, box_mesh((1.0, 0.1, 0.1), (40, 1, 1), SLAB), tmp_path)
    exact = p1_slab(1000.0, 500.0, thickness)
    given, taken = heat(tmp_path)["hot"][0] / 0.01, -heat(tmp_path)["cold"][0] / 0.01
    print(f"P1, a L = {thickness:g}: {given:.1f} and {taken:.1f} W/m2; exact {exact:.1f}")
    assert given == pytest.approx(exact, rel=1e-3)
    assert taken == pytest.approx(exact, rel=1e-3)


@pytest.mark.parametrize(("e_hot", "e_cold"), [(1.0, 1.0), (0.8, 0.5), (0.3, 0.2)])
def test_fvdom_between_grey_plates(tmp_path: Path, e_hot: float, e_cold: float) -> None:
    snap = thermal(
        (held("hot", 1000.0, e_hot), held("cold", 500.0, e_cold), replace(EMPTY, name="sides")),
        RadiationCase("fvDOM"),
        kappa=1e-4,
    )
    solve(snap, box_mesh((1.0, 0.1, 0.1), (20, 1, 1), SLAB), tmp_path)
    exact = plate_exchange(1000.0, 500.0, e_hot, e_cold)
    given = heat(tmp_path)["hot"][0] / 0.01
    print(f"fvDOM, e {e_hot:g} and {e_cold:g}: {given:.1f} W/m2; exact {exact:.1f}")
    assert given == pytest.approx(exact, rel=1e-3)


def crossed_strings(strips: int) -> float:
    """The hot wall's mean flux over `sigma (Th^4 - Tc^4)` in a unit square whose left and right
    walls are black and whose other two reradiate all they take: each wall cut into strips, the
    view factors by Hottel's crossed strings, the radiosities solved together."""
    edge = np.linspace(0.0, 1.0, strips + 1)
    low, high = edge[:-1], edge[1:]
    zero, one = np.zeros(strips), np.ones(strips)
    start = np.concatenate([np.c_[zero, low], np.c_[one, low], np.c_[low, zero], np.c_[low, one]])
    end = np.concatenate([np.c_[zero, high], np.c_[one, high], np.c_[high, zero], np.c_[high, one]])

    def distance(a: Any, b: Any) -> Any:
        return np.linalg.norm(a[:, None] - b[None], axis=2)

    crossed = distance(start, start) + distance(end, end)
    view = np.abs(crossed - distance(start, end) - distance(end, start)) * strips / 2
    wall = np.repeat(np.arange(4), strips)
    view[wall[:, None] == wall[None]] = 0.0
    system = np.eye(4 * strips) - view
    system[: 2 * strips] = np.eye(4 * strips)[: 2 * strips]
    given = np.zeros(4 * strips)
    given[:strips] = 1.0
    radiosity = np.linalg.solve(system, given)
    return float((radiosity - view @ radiosity)[:strips].mean())


def test_fvdom_in_a_square_cavity(tmp_path: Path) -> None:
    """1 m square, 20 x 20 cells, 1000 K facing 300 K, all black, the other two walls adiabatic."""
    exact = crossed_strings(80) * STEFAN_BOLTZMANN * (1000.0**4 - 300.0**4) * 0.1
    sides = {
        "xmin": ("hot", "wall"),
        "xmax": ("cold", "wall"),
        "ymin": ("adiabatic", "wall"),
        "ymax": ("adiabatic", "wall"),
        "zmin": ("sides", "empty"),
        "zmax": ("sides", "empty"),
    }
    errors = []
    for angles in (3, 6, 12):
        folder = tmp_path / str(angles)
        snap = thermal(
            (held("hot", 1000.0), held("cold", 300.0), free("adiabatic", 1000.0, 0.05), EMPTY),
            RadiationCase("fvDOM", azimuthal=angles, emissivity=1.0),
            residual_target=1e-6,
        )
        solve(snap, box_mesh((1.0, 1.0, 0.1), (20, 20, 1), sides), folder)
        found = heat(folder)
        errors.append(abs(found["hot"][1]) / exact - 1)
        lost = sum(whole for whole, _ in found.values()) / found["hot"][0]
        print(
            f"cavity, {4 * angles} directions: {-found['hot'][1]:.1f} W radiated, exact "
            f"{exact:.1f} ({100 * errors[-1]:+.2f} %); lost {100 * lost:.5f} %; adiabatic wall "
            f"{found['adiabatic'][0]:.4f} W"
        )
        assert abs(lost) < 1e-4
        assert abs(found["adiabatic"][0]) < 1e-3 * found["hot"][0]
    assert abs(errors[0]) < 0.03
    assert abs(errors[-1]) < 0.003
    assert abs(errors[2]) < abs(errors[1]) < abs(errors[0])


@pytest.mark.parametrize("model", ["P1", "fvDOM"])
def test_a_heated_duct_keeps_its_heat(tmp_path: Path, model: str) -> None:
    """A wall at 900 K, an adiabatic one, and openings that see 1000 K and 250 K."""
    speed, length, height = 1.0, 0.4, 0.1
    snap = thermal(
        (
            PatchCondition(
                "inlet",
                "patch",
                "velocity_inlet",
                velocity=(speed, 0.0, 0.0),
                thermal="fixedValue",
                temperature=300.0,
                radiation_temperature=1000.0,
            ),
            PatchCondition(
                "outlet",
                "patch",
                "pressure_outlet",
                pressure=0.0,
                thermal="inletOutlet",
                temperature=300.0,
                centroid=(length, height / 2, 0.0),
                radiation_temperature=250.0,
            ),
            held("hot", 900.0, 0.9),
            free("top", 900.0, height / 20),
            EMPTY,
        ),
        RadiationCase(model, absorption=3.0),
        residual_target=1e-6,
    )
    sides = {
        "xmin": ("inlet", "patch"),
        "xmax": ("outlet", "patch"),
        "ymin": ("hot", "wall"),
        "ymax": ("top", "wall"),
        "zmin": ("sides", "empty"),
        "zmax": ("sides", "empty"),
    }
    done = solve(snap, box_mesh((length, height, 0.01), (40, 20, 1), sides), tmp_path)
    from stokes_agent.foamascii import read_patch_flux

    flux = read_patch_flux(done.case, done.time, done.mesh)["outlet"]
    out = float((flux * np.ravel(done.field("T").patches["outlet"])).sum())
    gained = AIR["cp"] * (out + done.flux("inlet") * 300.0)
    found = heat(tmp_path)
    given = found["hot"][0] + found["top"][0] - found["inlet"][1] - found["outlet"][1]
    print(
        f"duct, {model}: the gas gains {gained:.3f} W; walls {found['hot'][0]:.3f} W "
        f"({-found['hot'][1]:.3f} radiated), openings {-found['inlet'][1]:.3f} and "
        f"{-found['outlet'][1]:.3f} W; difference {100 * (given / gained - 1):.3f} %"
    )
    assert given == pytest.approx(gained, rel=2e-3)
    assert found["inlet"][1] < 0 < found["outlet"][1]


def sandwich(hot: float, cold: float, gap: float, wall: float, conductivity: float) -> Any:
    """`(q, T1, T2)` through a gas gap, a solid and a gas gap, black surfaces: conduction beside
    the plates' exchange in each gap, in series with the solid."""

    def across(a: float, b: float) -> float:
        return AIR["kappa"] * (a - b) / gap + plate_exchange(a, b, 0.8, 0.8)

    low, high = cold, hot
    for _ in range(200):
        first = 0.5 * (low + high)
        flux = across(hot, first)
        second = first - flux * wall / conductivity
        low, high = (first, high) if across(second, cold) < flux else (low, first)
    return flux, first, second


def test_a_solid_between_two_gaps(tmp_path: Path) -> None:
    """800 K, 50 mm of gas, 20 mm of a solid at 1 W/(m K), 50 mm of gas, 300 K; e = 0.8."""
    gap, wall = 0.05, 0.02
    exact, first, second = sandwich(800.0, 300.0, gap, wall, 1.0)
    case = RadiationCase("fvDOM", emissivity=0.8)

    def gas(name: str, plate: PatchCondition, other: str, start: float) -> RegionCase:
        shared = PatchCondition(
            f"{name}_to_solid",
            "wall",
            "wall",
            thermal="coupled",
            radiation_relaxation=SAFETY,
        )
        away = PatchCondition(other, "wall", "wall", thermal="zeroGradient")
        patches = (plate, away, replace(EMPTY, name="sides"), shared)
        own = thermal(patches, replace(case, measured=(plate.name, shared.name)), T_ref=start)
        return RegionCase(name, "fluid", fluid=own, neighbours=("solid",))

    regions = (
        gas("hotgap", held("hot", 800.0, 0.8), "cold", 700.0),
        gas("coldgap", held("cold", 300.0, 0.8), "hot", 400.0),
        RegionCase(
            "solid",
            "solid",
            rho=2000.0,
            cp=800.0,
            kappa=1.0,
            T_init=550.0,
            patches=("hot", "cold"),
            neighbours=("coldgap", "hotgap"),
        ),
    )
    assert regions[0].fluid is not None
    snap = replace(regions[0].fluid, engine="of14.multiRegion", regions=regions)
    run_regions(snap, sandwich_mesh(gap, wall), tmp_path)
    given = heat(tmp_path, "hotgap")["hot"][0] / 0.01
    taken = -heat(tmp_path, "coldgap")["cold"][0] / 0.01
    through = heat(tmp_path, "hotgap")["hotgap_to_solid"]
    print(
        f"sandwich: {given:.1f} in, {taken:.1f} W/m2 out; exact {exact:.1f} with the solid at "
        f"{first:.1f} and {second:.1f} K; {100 * through[1] / -through[0]:.0f} % of it radiation"
    )
    assert given == pytest.approx(exact, rel=5e-3)
    assert taken == pytest.approx(exact, rel=5e-3)


def sandwich_mesh(gap: float, wall: float) -> str:
    """Three blocks along x, each its own cell zone."""
    from stokes.compile.foam import Dict, Entry, List_, Raw, render_file

    from .test_flow_conditions_engine import _patch

    xs = (0.0, gap, gap + wall, 2 * gap + wall)
    points = [(x, y, z) for x in xs for y, z in ((0, 0), (0.1, 0), (0.1, 0.1), (0, 0.1))]
    blocks = []
    flat = []
    for i, (zone, cells) in enumerate((("hotgap", 40), ("solid", 40), ("coldgap", 40))):
        a, b = 4 * i, 4 * (i + 1)
        blocks.append(
            f"hex ({a} {b} {b + 1} {a + 1} {a + 3} {b + 3} {b + 2} {a + 2}) {zone} "
            f"({cells} 1 1) simpleGrading (1 1 1)"
        )
        for j in range(4):
            n = (j + 1) % 4
            flat.append(f"({a + j} {a + n} {b + n} {b + j})")
    return render_file(
        "blockMeshDict",
        Dict(
            (
                Entry(
                    "vertices", Raw("(" + " ".join(f"({x} {y} {z})" for x, y, z in points) + ")")
                ),
                Entry("blocks", Raw("(" + " ".join(blocks) + ")")),
                Entry(
                    "boundary",
                    List_(
                        (
                            Entry("hot", _patch("wall", "(0 3 2 1)")),
                            Entry("cold", _patch("wall", "(12 13 14 15)")),
                            Entry("sides", _patch("empty", " ".join(flat))),
                        )
                    ),
                ),
            )
        ),
        location="system",
    )


def run_regions(snap: SolveSnapshot, mesh: str, case: Path) -> None:
    """Write, lint, mesh, split and solve a multi-region case, as the agent's jobs do."""
    from stokes_agent.engine_env import get_env
    from stokes_agent.jobs import _launch_libs
    from stokes_agent.lint import lint_text

    files, steps = case_for(snap)
    files["system/blockMeshDict"] = mesh
    for rel, text in files.items():
        found = lint_text(rel, text)
        assert not found, f"the agent's lint refused {rel}: {found[0].to_json()}"
        target = case / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, newline="\n")
    env = get_env(None).env
    split = ["splitMeshRegions", "-cellZones", "all", "-defaultRegion", "rest"]
    for argv in (["blockMesh"], split, list(steps[0]["argv"])):
        exe = shutil.which(argv[0], path=env.get("PATH"))
        assert exe, f"{argv[0]} is not on the captured PATH"
        done = subprocess.run(
            [exe, *_launch_libs(argv[0], case), *argv[1:]],
            cwd=case,
            env=dict(env),
            capture_output=True,
            text=True,
            timeout=900,
            check=False,
        )
        assert done.returncode == 0, f"{argv[0]}: {(done.stdout + done.stderr)[-3000:]}"


def test_a_duct_from_the_model_to_its_heat_balance(tmp_path: Path) -> None:
    """The whole chain on two processes: the settings, the mesh, the agent's job, the fields and
    `results.heat_balance`. Air at 300 K in the repository's square duct, its walls at 700 K."""
    from stokes.api import Session
    from tools.e2e_support import duct_project

    session = Session()
    ids = duct_project(session, tmp_path / "duct")
    session.execute("mesh.configure", values={"base_size": "4 [mm]"})
    session.execute("mesh.generate", wait=True)
    material = session.execute("material.create", name="air", kind="fluid", template="gas")
    session.execute("region.assign", target=ids["part"], material=material["id"], name="fluid")
    nodes = {n.name: n for n in session.require_project().root.walk() if n.type == "boundary"}
    session.execute("boundary.set", boundary=nodes["inlet"].id, values={"velocity": "0.5 [m/s]"})
    wall = next(n for n in nodes.values() if n.params.get("kind") == "wall")
    hot = {"thermal": "temperature", "temperature": "700 [K]", "emissivity": 0.8}
    session.execute("boundary.set", boundary=wall.id, values=hot)
    values = {"radiation": "fvDOM", "radiation_azimuthal": 2, "radiation_polar": 4}
    limits = {"iterations": 600, "residual_target": 1e-5, "write_interval": 600}
    session.execute("solve.configure", engine="of14.fluid", values={**values, **limits, "cores": 2})
    assert session.execute("solve.check")["state"] == "ready", session.execute("solve.check")
    started = session.execute("run.start", wait=True)
    status = session.execute("run.status", run=started["run"])
    assert status["state"] in ("done", "done_unconverged"), status
    assert "ILambda" in status["last_residuals"], status["last_residuals"]
    fields = {f["name"]: f for f in session.execute("run.fields", run=started["run"])["fields"]}
    assert fields["G"]["units"] == fields["radiativeHeatFlux"]["units"] == "W/m2"
    found = session.execute("results.heat_balance", run=started["run"])
    for row in found["surfaces"]:
        print(row)
    print(found["regions"][0])
    heated = next(row for row in found["surfaces"] if row["kind"] == "wall")
    assert heated["convective"] > 0 and heated["radiative"] > 0
    assert found["regions"][0]["imbalance"] < 0.01
