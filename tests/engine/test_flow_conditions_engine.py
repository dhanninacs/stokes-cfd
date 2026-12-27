"""The flow conditions of ADR-0022's 2026-12-15 addendum, against answers known beforehand.

Each case is written by the case writers, checked by the agent's lint, meshed with blockMesh (a few
thousand cells at most) and solved on the installed OpenFOAM 14, then read back and compared:

- a sliding wall: the Couette profile, linear between the plates;
- a turning inner cylinder: `u = A r + B / r` between concentric cylinders, in a closed case;
- a developed inlet between parallel plates: the peak stays 1.5 times the mean along the duct and
  the pressure falls by `12 mu U / H^2` per metre;
- a pressure inlet: Bernoulli, `U = sqrt(2 P0 / rho)` in a frictionless duct, on the incompressible
  solver, the fluid solver, and (isentropic) an ideal gas;
- an outlet that takes a share of the flow; a swirling inlet; a wall with convection; a rough
  wall; and the potential-flow start.

    STOKES_ENGINE_TESTS=1 STOKES_FOAMWIN_ENV=<of14-env.ps1> \\
        python -m pytest -q tests/engine/test_flow_conditions_engine.py
"""

from __future__ import annotations

import math
import shutil
import subprocess
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from stokes.compile.foam import Dict, Entry, List_, Raw, Word, render_file
from stokes.compile.snapshot import InitialFields, PatchCondition, SolveSnapshot
from stokes.run.executors import case_for

pytestmark = [pytest.mark.engine, pytest.mark.slow]

Box = tuple[float, float, float]
#: The six sides of a box, by the axis and the end.
SIDES = {
    "xmin": "(0 4 7 3)",
    "xmax": "(1 2 6 5)",
    "ymin": "(0 1 5 4)",
    "ymax": "(3 7 6 2)",
    "zmin": "(0 3 2 1)",
    "zmax": "(4 5 6 7)",
}


def _patch(kind: str, faces: str) -> Dict:
    return Dict((Entry("type", Word(kind)), Entry("faces", Raw(f"({faces})"))))


def box_mesh(size: Box, cells: tuple[int, int, int], patches: dict[str, tuple[str, str]]) -> str:
    """A box's blockMeshDict; ``patches`` maps a side to its patch name and type."""
    x, y, z = size
    points = [(0, 0, 0), (x, 0, 0), (x, y, 0), (0, y, 0)]
    points += [(a, b, z) for a, b, _ in points]
    sides: dict[tuple[str, str], list[str]] = {}
    for side, (name, kind) in patches.items():
        sides.setdefault((name, kind), []).append(SIDES[side])
    body = Dict(
        (
            Entry("vertices", Raw("(" + " ".join(f"({a} {b} {c})" for a, b, c in points) + ")")),
            Entry(
                "blocks",
                Raw(f"(hex (0 1 2 3 4 5 6 7) ({' '.join(map(str, cells))}) simpleGrading (1 1 1))"),
            ),
            Entry(
                "boundary",
                List_(
                    tuple(
                        Entry(name, _patch(kind, " ".join(faces)))
                        for (name, kind), faces in sides.items()
                    )
                ),
            ),
        )
    )
    return render_file("blockMeshDict", body, location="system")


class Solved:
    """A finished case: its mesh and the fields of its last time."""

    def __init__(self, case: Path, log: str) -> None:
        from stokes_agent.foamascii import read_mesh, read_points

        self.case = case
        self.log = log
        self.mesh = read_mesh(case)
        times = [p.name for p in case.iterdir() if p.is_dir() and p.name[0].isdigit()]
        self.time = max(times, key=float)
        moved = case / self.time / "polyMesh"
        # A sliding mesh is where it turned to (ADR-0057 addendum)
        points = read_points(moved) if (moved / "points").is_file() else self.mesh.points
        centres = np.zeros((self.mesh.cells, 3))
        count = np.zeros(self.mesh.cells)
        self.faces = np.array([points[f].mean(axis=0) for f in self.mesh.faces])
        for cells, faces in (
            (self.mesh.owner, self.faces),
            (self.mesh.neighbour, self.faces[: len(self.mesh.neighbour)]),
        ):
            np.add.at(centres, cells, faces)
            np.add.at(count, cells, 1)
        self.centres = centres / count[:, None]

    def field(self, name: str, time: str | None = None) -> Any:
        from stokes_agent.foamascii import read_field

        return read_field(self.case, time or self.time, name, self.mesh)

    def flux(self, patch: str) -> float:
        from stokes_agent.foamascii import read_patch_flux

        return float(read_patch_flux(self.case, self.time, self.mesh)[patch].sum())


def solve(snap: SolveSnapshot, mesh: str, case: Path) -> Solved:
    """Write, lint, mesh and solve a case, with the agent's own libraries and environment."""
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
    log = ""
    for argv in (["blockMesh"], *(list(step["argv"]) for step in steps)):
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
        log = done.stdout
    return Solved(case, log)


def flow(patches: tuple[PatchCondition, ...], **changes: Any) -> SolveSnapshot:
    given: dict[str, Any] = {
        "settings_id": "n_test",
        "engine": "of14.incompressibleFluid",
        "turbulence": "laminar",
        "iterations": 2000,
        "write_interval": 2000,
        "residual_target": 1e-7,
        "nu": 1e-5,
        "rho": 1.2,
        "orthogonal": True,
    }
    return SolveSnapshot(patches=patches, **{**given, **changes})


EMPTY = PatchCondition("sides", "empty", "empty")
SLIP = PatchCondition("walls", "wall", "slip_wall")
OUTLET = PatchCondition("outlet", "patch", "pressure_outlet", pressure=0.0)
DUCT = {
    "xmin": ("inlet", "patch"),
    "xmax": ("outlet", "patch"),
    "ymin": ("walls", "wall"),
    "ymax": ("walls", "wall"),
    "zmin": ("sides", "empty"),
    "zmax": ("sides", "empty"),
}


def test_a_sliding_wall_makes_the_couette_profile(tmp_path: Path) -> None:
    """Two plates 10 mm apart, the upper one sliding at 0.1 m/s, both ends open at one pressure."""
    height, speed = 0.01, 0.1
    snap = flow(
        (
            PatchCondition("ends", "patch", "pressure_outlet", pressure=0.0),
            PatchCondition("still", "wall", "wall"),
            PatchCondition("sliding", "wall", "wall", wall_velocity=(speed, 0.0, 0.0)),
            EMPTY,
        ),
    )
    sides = {**DUCT, "xmin": ("ends", "patch"), "xmax": ("ends", "patch")}
    sides |= {"ymin": ("still", "wall"), "ymax": ("sliding", "wall")}
    done = solve(snap, box_mesh((0.02, height, 0.001), (10, 20, 1), sides), tmp_path)
    u = done.field("U").internal[:, 0]
    exact = speed * done.centres[:, 1] / height
    worst = float(np.abs(u - exact).max()) / speed
    print(f"couette: largest error {100 * worst:.4f} % of the wall speed")
    assert worst < 0.002


def test_a_turning_cylinder_in_a_closed_housing(tmp_path: Path) -> None:
    """Radii 10 and 20 mm, the inner one at 60 rpm: no opening, so the pressure is pinned."""
    ri, ro, omega = 0.01, 0.02, 60 * 2 * math.pi / 60
    c = math.cos(math.pi / 4)
    points = [
        (s * r * c, t * r * c, z)
        for z in (0.0, 0.001)
        for r in (ri, ro)
        for s, t in ((1, 1), (-1, 1), (-1, -1), (1, -1))
    ]
    blocks, arcs, inner, outer, flat = [], [], [], [], []
    for k in range(4):
        n = (k + 1) % 4
        # Inner k, inner n, outer n, outer k is clockwise seen from +z: start at the outer ring.
        blocks.append(
            f"hex ({k} {4 + k} {4 + n} {n} {8 + k} {12 + k} {12 + n} {8 + n}) (16 24 1) "
            "simpleGrading (1 1 1)"
        )
        a = math.pi / 4 + (k + 0.5) * math.pi / 2
        for base, r in ((0, ri), (4, ro)):
            for dz, z in ((0, 0.0), (8, 0.001)):
                arcs.append(
                    f"arc {base + k + dz} {base + n + dz} ({r * math.cos(a)} {r * math.sin(a)} {z})"
                )
        inner.append(f"({k} {n} {8 + n} {8 + k})")
        outer.append(f"({4 + k} {12 + k} {12 + n} {4 + n})")
        flat.append(f"({k} {4 + k} {4 + n} {n}) ({8 + k} {8 + n} {12 + n} {12 + k})")
    mesh = render_file(
        "blockMeshDict",
        Dict(
            (
                Entry(
                    "vertices", Raw("(" + " ".join(f"({a} {b} {z})" for a, b, z in points) + ")")
                ),
                Entry("blocks", Raw("(" + " ".join(blocks) + ")")),
                Entry("edges", Raw("(" + " ".join(arcs) + ")")),
                Entry(
                    "boundary",
                    List_(
                        (
                            Entry("shaft", _patch("wall", " ".join(inner))),
                            Entry("housing", _patch("wall", " ".join(outer))),
                            Entry("sides", _patch("empty", " ".join(flat))),
                        )
                    ),
                ),
            )
        ),
        location="system",
    )
    snap = flow(
        (
            PatchCondition(
                "shaft",
                "wall",
                "wall",
                rotation_speed=omega,
                rotation_axis=(0.0, 0.0, 2.0),
                rotation_origin=(0.0, 0.0, 0.5),
            ),
            PatchCondition("housing", "wall", "wall"),
            EMPTY,
        ),
        nu=1e-4,
    )
    done = solve(snap, mesh, tmp_path)
    u, at = done.field("U").internal, done.centres
    r = np.hypot(at[:, 0], at[:, 1])
    turning = (at[:, 0] * u[:, 1] - at[:, 1] * u[:, 0]) / r
    a = -omega * ri**2 / (ro**2 - ri**2)
    b = omega * ri**2 * ro**2 / (ro**2 - ri**2)
    worst = float(np.abs(turning - (a * r + b / r)).max()) / (omega * ri)
    print(f"cylinders: largest error {100 * worst:.3f} % of the shaft's surface speed")
    assert turning.mean() > 0, "the shaft turns the wrong way"
    assert worst < 0.01


def test_a_developed_inlet_stays_developed(tmp_path: Path) -> None:
    """Plates 10 mm apart, Re 100 on the mean speed: an entrance length of about 6 mm times ten
    that a developed inlet does without."""
    height, mean, nu = 0.01, 0.1, 1e-5
    snap = flow(
        (
            PatchCondition(
                "inlet",
                "patch",
                "velocity_inlet",
                velocity=(mean, 0.0, 0.0),
                inlet_profile="laminar",
            ),
            OUTLET,
            PatchCondition("walls", "wall", "wall"),
            EMPTY,
        ),
        nu=nu,
    )
    cells = (50, 40, 1)
    done = solve(snap, box_mesh((0.1, height, 0.001), cells, DUCT), tmp_path)
    field = done.field("U")
    inlet = field.patches["inlet"][:, 0]
    y = done.centres[:, 1] / height
    exact = 6 * mean * y * (1 - y)
    worst = float(np.abs(field.internal[:, 0] - exact).max()) / mean
    p = done.field("p").internal
    x = done.centres[:, 0]
    columns = sorted({round(float(v), 6) for v in x})
    means = [float(p[np.isclose(x, v, atol=1e-6)].mean()) for v in (columns[5], columns[-5])]
    slope = (means[0] - means[1]) / (columns[-5] - columns[5])
    ratio = slope / (12 * nu * mean / height**2)
    print(
        f"developed inlet: peak/mean at the inlet {inlet.max() / inlet.mean():.4f}; largest error "
        f"along the duct {100 * worst:.3f} % of the mean; dp/dx {ratio:.5f} of 12 mu U / H^2"
    )
    assert inlet.mean() == pytest.approx(mean, rel=1e-6)
    # The profile is measured from the wall to the face centres, so the cells at the middle see a
    # slightly flat one: 1.9 % at 40 cells across, gone within a few cells.
    assert worst < 0.025
    assert ratio == pytest.approx(1.0, abs=0.01)


def _pressure_duct(total: float, start: float, **changes: Any) -> SolveSnapshot:
    thermal = bool(changes.get("energy"))
    hot = {"thermal": "inletOutlet", "temperature": 300.0} if thermal else {}
    wall = {"thermal": "zeroGradient"} if thermal else {}
    return flow(
        (
            PatchCondition(
                "inlet",
                "patch",
                "pressure_inlet",
                total_pressure=total,
                velocity=(start, 0.0, 0.0),
                **hot,
            ),
            PatchCondition("outlet", "patch", "pressure_outlet", pressure=0.0, **hot),
            PatchCondition("walls", "wall", "slip_wall", **wall),
            EMPTY,
        ),
        **changes,
    )


FLUID: dict[str, Any] = {
    "engine": "of14.fluid",
    "energy": True,
    "mu": 1.2e-5,
    "cp": 1005.0,
    "kappa": 0.026,
    "T_ref": 300.0,
}


@pytest.mark.parametrize("form", ["incompressible", "constant density", "ideal gas"])
def test_a_pressure_inlet_obeys_bernoulli(form: str, tmp_path: Path) -> None:
    total, rho = 60.0, 1.2
    changes: dict[str, Any] = {} if form == "incompressible" else dict(FLUID)
    expected = math.sqrt(2 * total / rho)
    if form == "ideal gas":
        gas = 8.31446261815324 / 0.02897
        gamma = 1005.0 / (1005.0 - gas)
        total = 10000.0
        changes |= {"density_model": "ideal_gas", "molar_mass": 0.02897}
    start = 0.5 * math.sqrt(2 * total / rho)  # as the solve snapshot starts it
    done = solve(
        _pressure_duct(total, start, iterations=400, write_interval=400, **changes),
        box_mesh((0.1, 0.01, 0.001), (20, 4, 1), DUCT),
        tmp_path,
    )
    u = done.field("U").internal[:, 0]
    if form == "ideal gas":
        # Isentropic from the total pressure to the outlet's, at the static temperature solved.
        ratio = (101325.0 + total) / 101325.0
        static = float(done.field("T").internal.mean())
        mach = math.sqrt(2 / (gamma - 1) * (ratio ** ((gamma - 1) / gamma) - 1))
        expected = mach * math.sqrt(gamma * gas * static)
    print(f"pressure inlet, {form}: U {u.mean():.4f} m/s against {expected:.4f}")
    assert u.mean() == pytest.approx(expected, rel=0.005)
    assert float(np.ptp(u)) < 0.01 * expected


def test_an_outlet_takes_its_share(tmp_path: Path) -> None:
    """A duct open at its end and along its top: the top takes 30 % of the mass flow in."""
    share = 0.3
    inflow = 1.2 * 0.1 * 0.01 * 0.001
    snap = flow(
        (
            PatchCondition("inlet", "patch", "velocity_inlet", velocity=(0.1, 0.0, 0.0)),
            OUTLET,
            PatchCondition("top", "patch", "mass_flow_outlet", mass_flow=share * inflow),
            PatchCondition("walls", "wall", "wall"),
            EMPTY,
        ),
        residual_target=1e-5,
    )
    sides = {**DUCT, "ymax": ("top", "patch")}
    done = solve(snap, box_mesh((0.03, 0.01, 0.001), (30, 20, 1), sides), tmp_path)
    taken = -done.flux("top") / done.flux("inlet")
    print(f"mass-flow outlet: {100 * taken:.3f} % of the inflow, asked for {100 * share} %")
    assert taken == pytest.approx(share, rel=1e-3)
    assert done.flux("outlet") > 0


def test_a_swirling_inlet_turns_about_the_flow(tmp_path: Path) -> None:
    side, spin = 0.02, 5.0
    snap = flow(
        (
            PatchCondition(
                "inlet", "patch", "mass_flow_inlet", mass_flow=1.2 * 0.1 * side**2, swirl=spin
            ),
            OUTLET,
            SLIP,
        ),
        iterations=50,
        write_interval=50,
        residual_target=1e-4,
    )
    sides = {k: (v if v[0] != "sides" else ("walls", "wall")) for k, v in DUCT.items()}
    done = solve(snap, box_mesh((0.04, side, side), (8, 8, 8), sides), tmp_path)
    patch = done.mesh.patch("inlet")
    at = done.faces[patch.start : patch.start + patch.size] - np.array([0, side / 2, side / 2])
    u = done.field("U").patches["inlet"]
    exact = np.stack([np.full(len(at), 0.1), -spin * at[:, 2], spin * at[:, 1]], axis=1)
    print(f"swirl: largest error {np.abs(u - exact).max():.2e} m/s")
    assert np.abs(u - exact).max() < 1e-6


def test_a_convecting_wall_loses_what_conduction_brings(tmp_path: Path) -> None:
    """A still layer between a plate at 400 K and one that loses heat to 300 K: the flux is
    `(400 - 300) / (L/k + 1/h)`, and the cold face sits at `300 + q/h`."""
    thick, h, kappa = 0.01, 20.0, 0.026
    snap = flow(
        (
            PatchCondition("hot", "wall", "wall", thermal="fixedValue", temperature=400.0),
            PatchCondition(
                "cold",
                "wall",
                "wall",
                thermal="convection",
                heat_transfer_coefficient=h,
                ambient_temperature=300.0,
            ),
            PatchCondition("ends", "wall", "wall", thermal="zeroGradient"),
            EMPTY,
        ),
        **FLUID,
    )
    sides = {**DUCT, "xmin": ("ends", "wall"), "xmax": ("ends", "wall")}
    sides |= {"ymin": ("hot", "wall"), "ymax": ("cold", "wall")}
    done = solve(snap, box_mesh((0.01, thick, 0.001), (4, 20, 1), sides), tmp_path)
    face = float(done.field("T").patches["cold"].mean())
    flux = 100.0 / (thick / kappa + 1 / h)
    print(f"convection: cold face {face:.4f} K against {300 + flux / h:.4f} K")
    assert face == pytest.approx(300 + flux / h, abs=0.02)


def _turbulent_duct(model: str, **wall: Any) -> SolveSnapshot:
    return flow(
        (
            PatchCondition(
                "inlet",
                "patch",
                "mass_flow_inlet",
                mass_flow=1.2 * 10.0 * 0.1 * 0.001,
                reference_speed=10.0,
                inlet_profile="turbulent",
                turbulence_mode="intensity_length",
                intensity=0.05,
                length_scale=0.007,
            ),
            OUTLET,
            PatchCondition("walls", "wall", "wall", **wall),
            EMPTY,
        ),
        turbulence=model,
        nu=1.5e-5,
        residual_target=1e-5,
    )


def _log_law_friction(height: float, speed: float, nu: float, ks: float) -> float:
    """The friction factor of a plane channel whose profile is the log law from wall to middle,
    `U / u* = (ln(E' u* (H/2) / nu) - 1) / kappa`, with OpenFOAM's constants (kappa 0.41, E 9.8) and
    the fully rough `E' = E / (1 + Cs ks+)`, Cs 0.5. Solved by fixed-point iteration."""
    friction = 0.05 * speed
    for _ in range(200):
        e = 9.8 / (1 + 0.5 * friction * ks / nu) if ks else 9.8
        friction = 0.41 * speed / (math.log(e * friction * height / 2 / nu) - 1)
    return 8 * (friction / speed) ** 2


def test_a_rough_wall_costs_the_log_law_s_friction(tmp_path: Path) -> None:
    """Plates 100 mm apart at 10 m/s (Re 133,000 on the hydraulic diameter) from a mass-flow inlet:
    smooth with k-omega SST, and with sand grains of 3 mm (fully rough, ks+ over 90) with k-epsilon.
    The k-omega models give a rough wall about 40 % too little (``setup.roughness_model``)."""
    height, speed, nu, ks = 0.1, 10.0, 1.5e-5, 0.003
    diameter = 2 * height
    found = {}
    for name, model, rough in (("smooth", "kOmegaSST", 0.0), ("rough", "kEpsilon", ks)):
        wall = {"roughness_height": rough, "roughness_constant": 0.5} if rough else {}
        done = solve(
            _turbulent_duct(model, **wall),
            box_mesh((8.0, height, 0.001), (160, 14, 1), DUCT),
            tmp_path / name,
        )
        x, p = done.centres[:, 0], done.field("p").internal
        ends = [float(p[np.abs(x - v) < 0.026].mean()) for v in (5.975, 7.475)]
        f = (ends[0] - ends[1]) / 1.5 * diameter / (0.5 * speed**2)
        law = _log_law_friction(height, speed, nu, rough)
        print(f"{name}: f {f:.5f}, log law {law:.5f}, converged at {done.time}")
        found[name] = (f, law)
    for f, law in found.values():
        assert f == pytest.approx(law, rel=0.12)
    assert found["rough"][0] > 2 * found["smooth"][0]


def test_the_potential_start_reaches_the_same_answer(tmp_path: Path) -> None:
    patches = (
        PatchCondition("inlet", "patch", "velocity_inlet", velocity=(0.1, 0.0, 0.0)),
        OUTLET,
        PatchCondition("walls", "wall", "wall"),
        EMPTY,
    )
    mesh = box_mesh((0.05, 0.01, 0.001), (50, 20, 1), DUCT)
    means = {}
    for name, start in (
        ("rest", None),
        ("inlets", InitialFields(velocity=(0.1, 0.0, 0.0))),
        ("potential", InitialFields(potential=True)),
    ):
        snap = flow(patches, initial=start, residual_target=1e-6)
        done = solve(snap, mesh, tmp_path / name)
        means[name] = done.field("U").internal
        print(f"{name}: stopped at iteration {done.time}")
    for name in ("inlets", "potential"):
        assert np.abs(means[name] - means["rest"]).max() < 1e-4
