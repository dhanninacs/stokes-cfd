"""Two set-up templates solved as they come, with only the values a person types.

    STOKES_FOAMWIN_ENV=<of14-env.ps1> STOKES_ENGINE_TESTS=1 \\
        python -m pytest -q -s tests/engine/test_setup_templates_engine.py

Natural convection is compared with the benchmark of a square cavity with one side warmer than the
other (G. de Vahl Davis, *Natural convection of air in a square cavity: a bench mark numerical
solution*, Int. J. Numer. Methods Fluids 3, 1983): at a Rayleigh number of 1e4 the largest vertical
speed on the horizontal mid-plane is 19.617 a / L, with a the thermal diffusivity. The largest
speed anywhere is a little more than that.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

pytestmark = [pytest.mark.engine, pytest.mark.slow]


def _box(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, size: list[float]) -> Any:
    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    from stokes.api import Session

    session = Session()
    session.execute("project.new", name="box", path=str(tmp_path / "box.stokes"))
    for at, height in ((0.0, size[2]), *(((-size[3]), size[3]) for _ in size[3:])):
        session.execute(
            "operation.create",
            type="primitive",
            params={"shape": "box", "size": [size[0], size[1], height], "position": [0, 0, at]},
            wait=True,
        )
    return session


def _apply(session: Any, template: str, given: dict[str, Any], **bodies: str) -> None:
    plan = session.execute("template.preview", template=template, **bodies)
    for entry in plan["boundaries"]:
        for value in entry["values"]:
            value["value"] = given.get(f"{entry['role']}.{value['name']}", value["value"])
    session.execute("template.apply", plan=plan)


def _solve(session: Any) -> dict[str, float]:
    mesh = session.execute("mesh.generate", wait=True)
    assert mesh["state"] == "done", mesh
    run = session.execute("run.start", wait=True)
    status = session.execute("run.status")
    assert run["state"] in ("done", "done_unconverged"), status["error"]
    print(run["state"], mesh["cells"], status["iterations"], status["user_monitors"])
    return {m["name"]: m["value"] for m in status["user_monitors"]}


def test_a_warm_cavity_turns_at_the_benchmark_speed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    side, hot, cold = 0.02204, 305.0, 295.0
    session = _box(tmp_path, monkeypatch, [side, 2 * side, side])
    _apply(
        session,
        "natural_convection",
        {"hot_wall.temperature": hot, "cold_wall.temperature": cold},
    )
    walls = {n.name: n for n in session.require_project().nodes() if n.type == "boundary"}
    assert set(walls) == {"hot_wall", "cold_wall"}
    session.execute(
        "mesh.configure", values={"two_d": "planar", "plane": "xz", "base_size": side / 40}
    )
    session.execute("solve.configure", values={"iterations": 3000, "residual_target": 1e-6})
    found = _solve(session)
    air = next(n.id for n in session.require_project().nodes() if n.type == "material")
    at = session.execute(
        "material.evaluate",
        material=air,
        T=[300.0],
        properties=["density", "viscosity", "specific_heat", "thermal_conductivity"],
    )
    rho, mu, cp, k = (float(at["properties"][n]["method"][0]) for n in at["properties"])
    nu, a = mu / rho, k / (rho * cp)
    rayleigh = 9.81 / 300.0 * (hot - cold) * side**3 / (nu * a)
    print("Ra", rayleigh, "speed in a/L", found["fastest"] * side / a, "mean T", found["mean_T"])
    assert rayleigh == pytest.approx(1e4, rel=0.06)
    assert found["fastest"] * side / a == pytest.approx(19.617, rel=0.06)
    assert found["mean_T"] == pytest.approx(300.0, abs=0.1)


def test_a_cooled_block_carries_its_heat_away(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The heat put into the block leaves with the coolant: Q = flux x area."""
    session = _box(tmp_path, monkeypatch, [0.04, 0.01, 0.005, 0.004])
    parts = [n.id for n in session.require_project().nodes() if n.type == "part"]
    _apply(
        session,
        "cooling",
        {
            "coolant_in.velocity": 0.05,
            "coolant_in.temperature": 293.0,
            "coolant_out.backflow_temperature": 293.0,
            "heated_face.heat_flux": 2e4,
        },
        fluid=parts[0],
        solid=parts[1],
    )
    session.execute("mesh.configure", values={"base_size": "1 [mm]"})
    heated = session.require_project().find("/regions/solid/boundaries/heated_face")
    assert heated is not None, "the heated face is the solid's"
    found = _solve(session)
    stream = session.execute("results.streams")["streams"][0]
    put_in = 2e4 * 0.04 * 0.01
    print(found, "heat carried", stream["heat"], "put in", put_in)
    assert stream["heat"] == pytest.approx(put_in, rel=0.05)
    assert found["hottest_wall"] > found["coolant_out_T"] > 293.0
