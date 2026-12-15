"""Body zones solved for real and compared with answers known beforehand (ADR-0057).

Each flow case goes the whole way a user's does: bodies made with the geometry commands, `zone.*`,
`mesh.generate`, `run.start`, and the fields read back from the job's folder.

- **porous**: a block that fills a frictionless duct: `dp = L (mu D U + rho F U^2 / 2)`, as a
  volume inside the flow (snappyHexMesh) and as the whole fluid body (blockMesh);
- **rotating**: a shaft in a cylinder with the frame turning out to half the gap: the exact profile
  between concentric cylinders, `u = A r + B / r`, across the zone's edge;
- **heat**: a chip on a channel with a porous block in it: the heat the water carries off is the
  power given, and the block is a zone of the channel's own mesh;
- **slab**: a solid with uniform heat and both faces fixed: `T_max - T_0 = q L^2 / (8 k)`.

    STOKES_ENGINE_TESTS=1 STOKES_FOAMWIN_ENV=<of14-env.ps1> \\
        python -m pytest -q -s tests/engine/test_zones_engine.py
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest

from tests.engine.test_flow_conditions_engine import Solved, box_mesh

pytestmark = [pytest.mark.engine, pytest.mark.slow]


@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    from stokes.api import Session

    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "a"))
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "h"))
    made = Session()
    made.execute("project.new", path=str(tmp_path / "p.stokes"), name="zones")
    made.execute("material.add_from_library", fluid="water_liquid", name="water")
    return made


def body(session: Any, shape: str, size: list[float], at: list[float], axis: str = "z") -> str:
    from tools.e2e_support import _output_part

    params = {"shape": shape, "size": size, "position": at, "axis": axis}
    made = session.execute("operation.create", type="primitive", params=params, wait=True)
    return str(_output_part(session, made))


def faces_where(session: Any, part: str, test: Any) -> list[list[int]]:
    """The faces of ``part`` whose every triangle corner passes ``test`` (an (n, 3) array)."""
    from stokes.geometry.store import GeometryStore
    from stokes.mesh.snapshot import _arrays

    positions, indices, ids = _arrays(GeometryStore.of(session).mesh(part))
    corners = np.asarray(positions)[np.asarray(indices).reshape(-1, 3)]
    good = test(corners.reshape(-1, 3)).reshape(-1, 3).all(axis=1)
    return [[int(f), int(f)] for f in np.unique(ids) if good[np.asarray(ids) == f].all()]


def flat_at(axis: int, *heights: float) -> Any:
    """A test for `faces_where` over whole triangles: lying in one of the planes across ``axis``."""

    def test(p: Any) -> Any:
        at = p[:, axis].reshape(-1, 3)
        flat = np.zeros(len(at), dtype=bool)
        for height in heights:
            flat |= (np.abs(at - height) < 1e-7).all(axis=1)
        return np.repeat(flat, 3)

    return test


def boundary(session: Any, part: str, name: str, kind: str, test: Any, **values: Any) -> None:
    members = [{"part": part, "faces": faces_where(session, part, test)}]
    tag = session.execute("tag.create", name=name, members=members, kind="boundary")["id"]
    session.execute("boundary.assign", target=tag, kind=kind, region="fluid", values=values or {})


def mesh(session: Any, part: str, mesher: str, size: str) -> dict[str, Any]:
    values = {"domain": "part", "domain_part": part, "base_size": size, "surface_size": size}
    session.execute("mesh.configure", mesher=mesher, values=values)
    session.execute("mesh.generate", wait=True, force=True)
    status: dict[str, Any] = session.execute("mesh.status")
    assert status["state"] == "done", status
    return status


def run(session: Any, home: Path, **settings: Any) -> Path:
    """Solve and return the job's folder."""
    session.execute("solve.configure", values=settings)
    session.execute("run.start", wait=True)
    status = session.execute("run.status")
    assert status["state"] in ("done", "done_unconverged"), status
    newest = max((home / "a").rglob("log.solve"), key=lambda p: p.stat().st_mtime)
    return newest.parent


def property_of(session: Any, name: str) -> float:
    found = session.execute("material.evaluate", material="water", properties=[name], T=[300.0])
    entry = found["properties"][name]
    return float((entry.get("method") or entry.get("library"))[0])


D, F = 5e7, 400.0  # 1/m2, 1/m
U = 0.5  # m/s


def duct(session: Any, *bodies: str) -> None:
    part = bodies[0]
    session.execute(
        "region.create", name="fluid", kind="fluid", bodies=list(bodies), material="water"
    )
    boundary(
        session, part, "inlet", "velocity_inlet", lambda p: p[:, 0] < 1e-6, velocity=f"{U} [m/s]"
    )
    boundary(session, part, "outlet", "pressure_outlet", lambda p: p[:, 0] > 0.1 - 1e-6)
    sides = [f for axis in (1, 2) for f in faces_where(session, part, flat_at(axis, 0.0, 0.02))]
    session.execute(
        "tag.create", name="walls", kind="boundary", members=[{"part": part, "faces": sides}]
    )
    session.execute("boundary.assign", target="walls", kind="wall", values={"shear": "slip"})


def drop(solved: Solved, rho: float) -> float:
    """The pressure lost from the first cells to the last, Pa."""
    x = solved.centres[:, 0]
    p = np.asarray(solved.field("p").internal)
    return float(rho * (p[x < x.min() + 1e-4].mean() - p[x > x.max() - 1e-4].mean()))


@pytest.mark.parametrize(
    ("where", "engine"),
    [
        ("inside", "of14.incompressibleFluid"),
        ("whole", "of14.incompressibleFluid"),
        ("whole", "coupled.simple"),
    ],
)
def test_a_porous_block_loses_the_pressure_its_law_says(
    session: Any, tmp_path: Path, where: str, engine: str
) -> None:
    rho, mu = property_of(session, "density"), property_of(session, "viscosity")
    pipe = body(session, "box", [0.1, 0.02, 0.02], [0.0, 0.0, 0.0])
    length = 0.1
    parts = [pipe]
    if where == "inside":
        length = 0.04
        parts.append(body(session, "box", [0.04, 0.02, 0.02], [0.03, 0.0, 0.0]))
    duct(session, *parts)
    coefficients = {f"darcy_{i}": f"{D} [1/m^2]" for i in (1, 2, 3)}
    coefficients |= {f"forchheimer_{i}": f"{F} [1/m]" for i in (1, 2, 3)}
    made = session.execute("zone.create", kind="porous_zone", body=parts[-1], **coefficients)
    assert (made["placement"], made["region"]["name"]) == (where, "fluid")
    status = mesh(session, pipe, "snappy" if where == "inside" else "blockmesh", "2 [mm]")
    solved = Solved(run(session, tmp_path, engine=engine, iterations=400, residual_target=1e-6), "")
    # Centre to centre, so a cell short of a duct that is porous from end to end (whose inlet, with
    # no pressure gradient at the face, adds about a third of a cell more: +0.7 % here).
    got = drop(solved, rho) * (1.0 if where == "inside" else 1.0 / (1.0 - 0.002 / 0.1))
    # A snapped inlet loses a sliver of its rim to the walls: the law is at the flow there is.
    speed = solved.flux("outlet") / 0.02**2
    wanted = length * (mu * D * speed + 0.5 * rho * F * speed**2)
    print(
        f"porous {where} {engine}: {status['cells']} cells, {got:.1f} Pa, law {wanted:.1f} Pa, "
        f"{got / wanted - 1:+.3%}"
    )
    assert got == pytest.approx(wanted, rel=0.01)


def test_a_turning_shaft_drives_the_exact_profile_across_the_zones_edge(
    session: Any, tmp_path: Path
) -> None:
    from tools.e2e_support import _output_part

    inner, outer, height, speed = 0.010, 0.020, 0.010, 0.02  # m, m, m, rad/s
    housing = body(session, "cylinder", [outer, height, 0.0], [0.0, 0.0, 0.0])
    shaft = body(session, "cylinder", [inner, height, 0.0], [0.0, 0.0, 0.0])
    cut = session.execute(
        "operation.create",
        type="boolean",
        inputs=[housing],
        params={"op": "cut", "tools": [shaft]},
        wait=True,
    )
    gap = str(_output_part(session, cut))
    zone = body(session, "cylinder", [0.015, height, 0.0], [0.0, 0.0, 0.0])
    session.execute("region.create", name="fluid", kind="fluid", bodies=[gap], material="water")

    def radius(p: Any) -> Any:
        return np.hypot(p[:, 0], p[:, 1])

    boundary(session, gap, "shaft", "wall", lambda p: np.abs(radius(p) - inner) < 1e-4)
    boundary(session, gap, "casing", "wall", lambda p: np.abs(radius(p) - outer) < 1e-4)
    boundary(
        session,
        gap,
        "ends",
        "wall",
        flat_at(2, 0.0, height),
        shear="slip",
    )
    made = session.execute(
        "zone.create",
        kind="rotating_zone",
        body=zone,
        axis=[0, 0, 1],
        speed=f"{speed} [rad/s]",
        stationary=["ends"],
    )
    states = {wall["patch"]: wall["state"] for wall in made["walls"]}
    assert states == {"shaft": "turns", "ends": "still"}, made
    assert made["placement"] == "inside"
    status = mesh(session, gap, "snappy", "1 [mm]")
    solved = Solved(run(session, tmp_path, iterations=3000, residual_target=1e-6), "")
    x, y, z = solved.centres.T
    r = np.hypot(x, y)
    u = np.asarray(solved.field("U").internal)
    swirl = (x * u[:, 1] - y * u[:, 0]) / r
    a = -speed * inner**2 / (outer**2 - inner**2)
    b = speed * inner**2 * outer**2 / (outer**2 - inner**2)
    exact = a * r + b / r
    top = speed * inner
    middle = np.abs(z - height / 2) < 0.003
    error = np.abs(swirl - exact)[middle] / top
    print(
        f"rotating: {status['cells']} cells, error over the shaft's speed: mean "
        f"{error.mean():.3%}, largest {error.max():.3%}"
    )
    assert error.mean() < 0.01
    assert error.max() < 0.05


@pytest.mark.parametrize("engine", ["of14.fluid", "coupled.simple"])
def test_a_chips_heat_leaves_with_the_water(session: Any, tmp_path: Path, engine: str) -> None:
    """Also the multi-region form of an inside zone: the porous block fills the channel, so the
    channel's downstream half is reached only through it."""
    power, speed = 20.0, 0.1
    channel = body(session, "box", [0.04, 0.01, 0.01], [0.0, 0.0, 0.0])
    block = body(session, "box", [0.01, 0.01, 0.01], [0.015, 0.0, 0.0])
    chip = body(session, "box", [0.01, 0.006, 0.004], [0.015, 0.002, 0.01])
    session.execute("material.add_from_library", fluid="aluminium", name="aluminium")
    session.execute("region.create", name="fluid", kind="fluid", bodies=[channel], material="water")
    session.execute("region.create", name="chip", kind="solid", bodies=[chip], material="aluminium")
    boundary(
        session,
        channel,
        "inlet",
        "velocity_inlet",
        lambda p: p[:, 0] < 1e-6,
        velocity=f"{speed} [m/s]",
        temperature="300 [K]",
    )
    boundary(session, channel, "outlet", "pressure_outlet", lambda p: p[:, 0] > 0.04 - 1e-6)
    heat = session.execute("zone.create", kind="heat_source", body=chip, power=f"{power} [W]")
    assert heat["placement"] == "whole"
    assert "energy" in heat["problem"]
    session.execute("solve.configure", values={"energy": True, "engine": engine})
    porous = session.execute(
        "zone.create",
        kind="porous_zone",
        body=block,
        **{f"darcy_{i}": f"{D} [1/m^2]" for i in (1, 2, 3)},
    )
    assert porous["placement"] == "inside"
    if engine == "coupled.simple":
        # Several regions on a coupled solver: heat in the solids, and no other zone.
        assert "heat sources in solids" in porous["problem"]
        session.execute("zone.delete", zone=porous["id"])
    assert {z["problem"] for z in session.execute("zone.list")["zones"]} == {""}
    status = mesh(session, channel, "snappy", "1 [mm]")
    case = run(session, tmp_path, iterations=600, residual_target=1e-7)
    from stokes_agent.foamascii import read_field, read_mesh, read_patch_flux

    own = case / "constant" / "fluid" / "polyMesh"
    held = own / "cellZones"
    zones = held.read_text() if held.is_file() else ""
    region = tmp_path / "one"
    (region / "constant").mkdir(parents=True)
    own.rename(region / "constant" / "polyMesh")
    latest = max((p for p in case.iterdir() if p.name.isdigit()), key=lambda p: int(p.name))
    (latest / "fluid").rename(region / latest.name)
    grid = read_mesh(region)
    flux = read_patch_flux(region, latest.name, grid)
    temperature = read_field(region, latest.name, "T", grid).internal
    outlet = next(p for p in grid.patches if p.name == "outlet")
    owner = np.asarray(grid.owner)[outlet.start : outlet.start + outlet.size]
    rise = float((flux["outlet"] * (np.asarray(temperature)[owner] - 300.0)).sum())
    carried = rise * property_of(session, "specific_heat")
    print(
        f"chip {engine}: {status['cells']} cells, {power} W given, {carried:.3f} W carried off "
        f"({carried / power - 1:+.3%}); {zones[zones.find('in_') :][:40]!r}"
    )
    assert ("in_" in zones) == (engine == "of14.fluid")
    assert carried == pytest.approx(power, rel=0.01)


def test_a_chips_heat_leaves_by_air_and_by_radiation(session: Any) -> None:
    """A heat source and radiation together in several regions (ADR-0057 and ADR-0058): the two
    share `constant/fvModels`, and the conjugate wall has to pass both fluxes on."""
    power = 1.0
    channel = body(session, "box", [0.04, 0.01, 0.01], [0.0, 0.0, 0.0])
    chip = body(session, "box", [0.01, 0.006, 0.004], [0.015, 0.002, 0.01])
    session.execute("material.create", name="air", kind="fluid", template="gas")
    session.execute("material.add_from_library", fluid="aluminium", name="aluminium")
    session.execute("region.create", name="fluid", kind="fluid", bodies=[channel], material="air")
    session.execute("region.create", name="chip", kind="solid", bodies=[chip], material="aluminium")
    flow = {"velocity": "0.5 [m/s]", "temperature": "300 [K]"}
    boundary(session, channel, "inlet", "velocity_inlet", lambda p: p[:, 0] < 1e-6, **flow)
    boundary(session, channel, "outlet", "pressure_outlet", lambda p: p[:, 0] > 0.04 - 1e-6)
    session.execute("zone.create", kind="heat_source", body=chip, power=f"{power} [W]")
    values = {"energy": True, "radiation": "fvDOM", "radiation_azimuthal": 2, "radiation_polar": 4}
    session.execute(
        "solve.configure", engine="of14.fluid", values={**values, "wall_emissivity": 0.8}
    )
    mesh(session, channel, "snappy", "1 [mm]")
    limits = {"iterations": 3000, "residual_target": 1e-6, "write_interval": 3000}
    session.execute("solve.configure", values=limits)
    assert session.execute("solve.check")["state"] == "ready", session.execute("solve.check")
    started = session.execute("run.start", wait=True)
    status = session.execute("run.status", run=started["run"])
    assert status["state"] in ("done", "done_unconverged"), status
    found = session.execute("results.heat_balance", run=started["run"])
    for row in (*found["surfaces"], *found["regions"]):
        print(row)
    into_air = [r for r in found["surfaces"] if "chip" in str(r["name"]) and r["region"] == "fluid"]
    assert len(into_air) == 1 and into_air[0]["radiative"] > 0
    total = into_air[0]["convective"] + into_air[0]["radiative"]
    print(f"{power} W given, {total:.4f} W into the air, {into_air[0]['radiative']:.4f} radiated")
    assert total == pytest.approx(power, rel=0.02)


def test_a_slab_with_heat_in_it_is_hottest_in_the_middle(tmp_path: Path) -> None:
    """The multi-region writer's own solid files, solved alone with both faces held."""
    import shutil
    import subprocess

    from stokes.compile.foam import Dict, Entry, Word, render_file
    from stokes.compile.of14.multi_region import _solid_files
    from stokes.compile.of14.zones import solid_files
    from stokes.compile.snapshot import RegionCase
    from stokes.compile.zone_case import ZoneCase
    from stokes_agent.engine_env import get_env

    thick, k, q, held = 0.02, 200.0, 5e7, 300.0
    region = RegionCase(
        name="slab",
        kind="solid",
        rho=2700.0,
        cp=900.0,
        kappa=k,
        T_init=held,
        patches=("sides",),
        zones=(ZoneCase("heater", "heat_source", power=q * thick * 0.01 * 0.01),),
    )
    files = {**_solid_files(region), **solid_files(region)}
    files = {path.replace("/slab/", "/"): text for path, text in files.items()}
    files["0/T"] = files["0/T"].replace(
        "    sides",
        f"    cold\n    {{\n        type fixedValue;\n        value uniform {held};\n"
        "    }\n    sides",
        1,
    )
    files["system/controlDict"] = render_file(
        "controlDict",
        Dict(
            (
                Entry("solver", Word("solid")),
                Entry("startFrom", Word("startTime")),
                Entry("startTime", 0),
                Entry("stopAt", Word("endTime")),
                Entry("endTime", 50),
                Entry("deltaT", 1),
                Entry("writeControl", Word("timeStep")),
                Entry("writeInterval", 50),
                Entry("writePrecision", 12),
                Entry("runTimeModifiable", False),
            )
        ),
        location="system",
    )
    side = ("sides", "wall")
    files["system/blockMeshDict"] = box_mesh(
        (thick, 0.01, 0.01),
        (80, 2, 2),
        {
            "xmin": ("cold", "patch"),
            "xmax": ("cold", "patch"),
            "ymin": side,
            "ymax": side,
            "zmin": side,
            "zmax": side,
        },
    )
    for path, text in files.items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(text, newline="\n")
    env = dict(get_env(None).env)
    for argv in (["blockMesh"], ["foamRun"]):
        exe = shutil.which(argv[0], path=env.get("PATH"))
        assert exe
        done = subprocess.run(
            [exe], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=300, check=False
        )
        assert done.returncode == 0, (done.stdout + done.stderr)[-3000:]
    solved = Solved(tmp_path, "")
    x = solved.centres[:, 0]
    temperature = np.asarray(solved.field("T").internal)
    exact = held + q / (2 * k) * x * (thick - x)
    peak = q * thick**2 / (8 * k)
    off = float(np.abs(temperature - exact).max() / peak)
    print(
        f"slab: hottest cell {temperature.max() - held:.4f} K, q L^2/8k = {peak:.4f} K, "
        f"largest error {off:.3%}"
    )
    assert temperature.max() - held == pytest.approx(peak, rel=1e-3)
    assert off < 2e-3
