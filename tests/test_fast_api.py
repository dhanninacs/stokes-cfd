"""``fast.*`` and the Fast routes (ADR-0047), through ``Session.execute`` on a real project: an
implicit box with the default internal set-up (water, an inlet, an outlet, walls).

The reading of the case runs without a GPU; starting the preview, the routes and a live edit are
``gpu`` tests.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("OCP")

import stokes.geometry.model  # noqa: F401 - the operation node types
from stokes.api import Session
from stokes.errors import StokesError
from stokes.geometry.store import GeometryStore
from tests.test_implicit_operations import (  # noqa: F401 - the module's workers fixture
    implicit,
    new_session,
    reference_workers,
)

TOKEN = "t" * 32
SPEED = 0.05


def _duct(session: Session, speed: float = SPEED) -> str:
    """A 60 x 20 x 20 mm box along x with the internal defaults: inlet -x, outlet +x, walls."""
    from stokes.geometry.retag import faces_of

    info = implicit(
        session, "implicit_primitive", kind="box", size=[0.06, 0.02, 0.02], position=[0, 0, 0]
    )
    part = str(info["outputs"][0])
    mesh = GeometryStore.of(session).mesh(part)
    assert mesh is not None
    faces, _ = faces_of(mesh)
    low = [i for i, f in faces.items() if f.normal[0] < -0.99]
    high = [i for i, f in faces.items() if f.normal[0] > 0.99]
    session.execute(
        "setup.defaults",
        target=part,
        template="internal",
        inlet=[{"part": part, "faces": low}],
        outlet=[{"part": part, "faces": high}],
        velocity=f"{speed} [m/s]",
    )
    return part


def _boundary(session: Session, kind: str) -> Any:  # Any: a model Node
    return next(
        n
        for n in session.require_project().root.walk()
        if n.type == "boundary" and n.params.get("kind") == kind
    )


def test_the_case_reads_the_fluid_its_ports_and_its_material(tmp_path: Path) -> None:
    from stokes.api.fast_inputs import case_from_session
    from stokes.fast.wgsl import compile_field

    session = new_session(tmp_path)
    _duct(session)
    case, density = case_from_session(session)
    assert {p.name: p.kind for p in case.ports} == {"inlet": "inlet", "outlet": "outlet"}
    inlet = case.inlets[0]
    # Against the outward -x. The direction is the tessellated face's normal, square to the axes
    # to about 1e-7 only (measured: 1.3e-8 m/s across at 0.05 m/s), so the tolerance is a share
    # of the speed; the lattice's own error is four orders above it.
    assert inlet.velocity == pytest.approx((SPEED, 0.0, 0.0), abs=1e-6 * SPEED)
    assert inlet.normal == pytest.approx((-1.0, 0.0, 0.0), abs=1e-3)
    assert case.outlets[0].normal == pytest.approx((1.0, 0.0, 0.0), abs=1e-3)
    assert case.low == pytest.approx((-0.03, -0.01, -0.01))
    assert case.high == pytest.approx((0.03, 0.01, 0.01))
    assert 900.0 < density < 1100.0
    assert 5e-7 < case.nu < 2e-6  # water
    assert compile_field(case.field_text).startswith("fn phi")
    GeometryStore.of(session).close()


def test_the_case_reads_the_turbulence_model_the_solve_is_set_to(tmp_path: Path) -> None:
    """The preview follows the solve's model (ADR-0047 addendum 8): the case carries its name and
    family from ``/solver/settings``, and a project that never set one is laminar."""
    from stokes.api.fast_inputs import case_from_session
    from stokes.fast.following import follow

    session = new_session(tmp_path)
    _duct(session)
    case, _density = case_from_session(session)
    assert (case.solve_model, case.solve_family) == ("laminar", "laminar")
    assert follow(case.solve_model, case.solve_family).closure is None
    session.execute("solve.configure", values={"turbulence": "kOmegaSST"})
    case, _density = case_from_session(session)
    assert (case.solve_model, case.solve_family) == ("kOmegaSST", "RAS")
    got = follow(case.solve_model, case.solve_family)
    assert got.closure == "spalart_allmaras" and "kOmegaSST" in got.note


def test_a_planar_2d_mesh_setting_makes_the_case_2d(tmp_path: Path) -> None:
    """The 2D mode is a mesh setting (ADR-0031); the preview follows it (ADR-0047 addendum 10):
    the axis across the plane and the slab's depth. Axisymmetric stays 3D."""
    from stokes.api.fast_inputs import case_from_session

    session = new_session(tmp_path)
    _duct(session)
    assert case_from_session(session)[0].flat == -1
    session.execute("mesh.configure", mesher="snappy", values={"two_d": "planar", "plane": "xy"})
    case = case_from_session(session)[0]
    assert case.flat == 2 and case.depth == pytest.approx(0.02)
    session.execute("mesh.configure", mesher="snappy", values={"plane": "xz"})
    assert case_from_session(session)[0].flat == 1
    session.execute("mesh.configure", mesher="blockmesh", values={"two_d": "axisymmetric"})
    assert case_from_session(session)[0].flat == -1
    GeometryStore.of(session).close()


def test_a_boundary_kind_fast_mode_does_not_model_is_refused_by_name(tmp_path: Path) -> None:
    session = new_session(tmp_path)
    _duct(session)
    walls = _boundary(session, "wall")
    session.execute("boundary.set", boundary=walls.id, kind="symmetry")
    with pytest.raises(StokesError) as caught:
        session.execute("fast.start")
    assert caught.value.code == "fast.unsupported_boundary"
    assert "symmetry" in caught.value.message
    GeometryStore.of(session).close()


def test_a_storage_the_lattice_does_not_have_is_refused_before_anything_starts(
    tmp_path: Path,
) -> None:
    session = new_session(tmp_path)
    _duct(session)
    with pytest.raises(StokesError) as caught:
        session.execute("fast.start", storage="f8")
    assert caught.value.code == "fast.invalid" and "storage" in caught.value.message
    assert session.execute("fast.status") == {"state": "off"}
    GeometryStore.of(session).close()


@pytest.mark.gpu
def test_the_start_takes_the_storage_the_closure_and_the_warm_start(tmp_path: Path) -> None:
    """Round 4's options through the command (ADR-0047 addendum 4): 16-bit storage where the GPU
    has it, a closure by name, and a start from rest when the warm start is switched off."""
    session = new_session(tmp_path)
    _duct(session)
    started = session.execute(
        "fast.start", fidelity=4, storage="f16", turbulence="wale", warm_start=False
    )
    assert started["started"]
    status = _wait(session, lambda s: s["frame"]["step"] > 500)
    half = session.execute("fast.check")["adapter"]["f16"]
    assert status["storage"] == ("f16" if half else "f32")
    assert status["turbulence"] == "wale" and status["warm_start"] is False
    assert status["warming"] is False and status["grid"]["fidelity"] == 4  # no coarse pass
    assert session.execute("fast.stop") == {"stopped": True}

    # With the warm start (the default) the same run settles a coarse lattice first.
    session.execute("fast.start", fidelity=4)
    coarse = _wait(session, lambda s: s.get("grid", {}).get("fidelity") == 2)
    assert coarse["warming"] and coarse["fidelity"] == 4 and coarse["storage"] == "f32"
    _wait(session, lambda s: s.get("grid", {}).get("fidelity") == 4 and not s["warming"])
    assert session.execute("fast.stop") == {"stopped": True}
    GeometryStore.of(session).close()


def test_the_commands_answer_when_nothing_runs() -> None:
    session = Session()
    assert session.execute("fast.status") == {"state": "off"}
    assert session.execute("fast.stop") == {"stopped": False}
    session.execute("project.new", name="empty")
    with pytest.raises(StokesError) as caught:
        session.execute("fast.configure", fidelity=3)
    assert caught.value.code == "fast.not_running"
    with pytest.raises(StokesError) as started:
        session.execute("fast.start")
    assert started.value.code == "fast.invalid"  # no fluid region yet
    checked = session.execute("fast.check")
    assert isinstance(checked["available"], bool)


def test_the_plane_routes_answer_no_content_when_nothing_runs() -> None:
    """A client that asks for the plane as the preview stops is not at fault: 204, not an error
    (a 404 there put an error in the browser's console on every Stop)."""
    from fastapi.testclient import TestClient

    from stokes.server.app import create_app

    client = TestClient(create_app(Session(), token=TOKEN, dist_dir=None))
    for route in ("/api/fast/slice?", "/api/fast/field?field=U&"):
        answer = client.get(f"{route}token={TOKEN}")
        assert answer.status_code == 204 and answer.content == b""
    assert client.get(f"/api/fast/field?field=Q&token={TOKEN}").status_code == 400
    assert client.get("/api/fast/slice").status_code == 401


def _wait(
    session: Session, condition: Any, seconds: float = 60.0
) -> dict[str, Any]:  # Any: a predicate; JSON
    deadline = time.monotonic() + seconds
    status: dict[str, Any] = {}
    while time.monotonic() < deadline:
        status = session.execute("fast.status")
        assert status["state"] != "failed", status
        if condition(status):
            return status
        time.sleep(0.25)
    raise AssertionError(f"timed out: {status}")


@pytest.mark.gpu
def test_the_preview_runs_serves_its_plane_and_follows_an_edit(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from stokes.server.app import create_app

    session = new_session(tmp_path)
    _duct(session)
    started = session.execute("fast.start", fidelity=1)
    assert started["ports"] == ["inlet", "outlet"]
    status = _wait(session, lambda s: s["frame"]["vertices"] > 0 and s["frame"]["step"] > 5000)
    assert status["grid"]["fidelity"] >= 1
    client = TestClient(create_app(session, token=TOKEN, dist_dir=None))
    assert client.get("/api/fast/slice").status_code == 401  # the token, as every route
    mesh = client.get(f"/api/fast/slice?token={TOKEN}")
    field = client.get(f"/api/fast/field?field=U&token={TOKEN}")
    assert mesh.status_code == 200 and field.status_code == 200
    assert mesh.headers["X-Fast-Key"] and mesh.headers["X-Fast-Key"].count(":") == 3
    assert client.get(f"/api/fast/field?field=Q&token={TOKEN}").status_code == 400
    assert status["density"] == pytest.approx(998.0, rel=0.02) and status["automatic_plane"]
    assert 0 < status["grid"]["fluid_cells"] < status["grid"]["cells"]
    assert abs(status["frame"]["imbalance"]) < 0.05

    # The plane normal to x, a quarter of the way along, then the automatic one again.
    moved = session.execute(
        "fast.configure", axis=0, offset="-15 [mm]", turbulence="smagorinsky", wall_model="off"
    )
    assert moved["wall_model"] == "off"
    assert moved["turbulence"] == "smagorinsky" and moved["zones"] == [
        {"name": "fluid", "kind": "fluid"}
    ]
    assert not moved["thermal"] and status["frame"]["streams"][0]["flow"] > 0.0
    assert not moved["automatic_plane"]
    quarter = _wait(session, lambda s: s["frame"]["axis"] == 0)
    assert quarter["frame"]["plane"] == pytest.approx(0.25 * quarter["grid"]["nx"], abs=2)
    assert session.execute("fast.configure", axis=-1)["automatic_plane"]
    _wait(session, lambda s: s["frame"]["axis"] != 0)

    # Double the inlet speed through the model: the running preview picks it up on its own.
    before = status["frame"]["inlet_speed"]
    session.execute(
        "parameter.set",
        node=_boundary(session, "velocity_inlet").id,
        name="velocity",
        value="0.1 [m/s]",
    )
    after = _wait(session, lambda s: s["frame"]["inlet_speed"] > 1.8 * before)
    assert after["state"] == "running"

    assert session.execute("fast.stop") == {"stopped": True}
    assert session.execute("fast.status") == {"state": "off"}
    assert client.get(f"/api/fast/slice?token={TOKEN}").status_code == 204
    GeometryStore.of(session).close()


@pytest.mark.gpu
def test_a_solve_set_to_komega_sst_previews_with_spalart_allmaras_and_says_so(
    tmp_path: Path,
) -> None:
    """Part B of plan FAST-TURB-3: with ``turbulence`` left at ``auto`` the preview of a project
    whose solve is k-omega SST runs Spalart-Allmaras with the wall model and the status names both;
    a closure chosen by hand wins; editing the solve's model while the preview runs is followed."""
    session = new_session(tmp_path)
    _duct(session, speed=0.3)  # water, 20 mm: cell Reynolds number 187 at fidelity 2
    session.execute("solve.configure", values={"turbulence": "kOmegaSST"})
    session.execute("fast.start", fidelity=2, warm_start=False)
    status = _wait(
        session, lambda s: s.get("closure") == "spalart_allmaras" and s["frame"]["step"] > 0
    )
    assert status["turbulence"] == "auto" and status["les"] and status["wall"] == "spalding"
    following = status["following"]
    assert following["active"] and following["solve_model"] == "kOmegaSST"
    assert following["closure"] == "spalart_allmaras" and not following["same"]
    assert following["note"] == "the solve uses kOmegaSST; the preview runs Spalart-Allmaras"

    # A hand-chosen closure wins, and the status says it is not following.
    by_hand = session.execute("fast.configure", turbulence="wale")
    assert by_hand["following"]["active"] is False
    _wait(session, lambda s: s["closure"] == "wale")

    # Back to automatic, then the solve's model changes to LES WALE: the preview follows it.
    session.execute("fast.configure", turbulence="auto")
    session.execute("solve.configure", values={"turbulence": "WALE"})
    status = _wait(session, lambda s: s["following"]["solve_model"] == "WALE", 30.0)
    assert status["closure"] == "wale" and status["following"]["same"]
    assert session.execute("fast.stop") == {"stopped": True}
    GeometryStore.of(session).close()


def _software_adapter() -> bool:
    try:
        from stokes.fast.device import list_adapters

        return any(a.software for a in list_adapters())
    except StokesError:
        return False


@pytest.mark.gpu
def test_a_preview_runs_on_the_cpu(tmp_path: Path) -> None:
    """The same shaders on the CPU's software adapter: the run starts, steps, says where it is."""
    if not _software_adapter():
        pytest.skip("no software adapter on this computer")
    session = new_session(tmp_path)
    _duct(session)
    try:
        session.execute("fast.start", fidelity=1, device="cpu")
        deadline = time.monotonic() + 120.0
        status: dict[str, Any] = {}  # Any: JSON
        while time.monotonic() < deadline:
            status = session.execute("fast.status")
            assert status["state"] != "failed", status
            if status.get("frame", {}).get("step", 0) > 200:
                break
            time.sleep(0.5)
        assert status["device"] == "cpu" and status["adapter"]["software"] is True, status
        assert status["frame"]["step"] > 200 and not status["frame"]["unstable"]
    finally:
        session.execute("fast.stop")


@pytest.mark.gpu
def test_confirm_runs_on_a_running_preview_and_reports_beside_it(tmp_path: Path) -> None:
    """Confirm (ADR-0050) on a cube of water through fast.start, then fast.confirm on its cells:
    the streams, the comparison with the preview, and the state in fast.status. Solved on the CPU
    unless STOKES_CONFIRM_GPU_PYTHON names a Python with CuPy and nvmath-python."""
    from stokes.geometry.retag import faces_of

    session = new_session(tmp_path)
    info = implicit(
        session, "implicit_primitive", kind="box", size=[0.02, 0.02, 0.02], position=[0, 0, 0]
    )
    part = str(info["outputs"][0])
    mesh = GeometryStore.of(session).mesh(part)
    assert mesh is not None
    faces, _ = faces_of(mesh)
    session.execute(
        "setup.defaults", target=part, template="internal",
        inlet=[{"part": part, "faces": [i for i, f in faces.items() if f.normal[0] < -0.99]}],
        outlet=[{"part": part, "faces": [i for i, f in faces.items() if f.normal[0] > 0.99]}],
        velocity="0.01 [m/s]",
    )  # fmt: skip
    session.execute("fast.start", fidelity=1)
    try:
        deadline = time.monotonic() + 120
        status: dict[str, Any] = {}  # Any: JSON
        while time.monotonic() < deadline:
            time.sleep(1.0)
            status = session.execute("fast.status")
            frame = status.get("frame") or {}
            if frame.get("step", 0) > 3000 and frame.get("streams"):
                break
        started = session.execute("fast.confirm")
        assert started["state"] == "running"
        with pytest.raises(StokesError, match="already running"):
            session.execute("fast.confirm")
        deadline = time.monotonic() + 600
        while time.monotonic() < deadline:
            time.sleep(1.0)
            confirm = session.execute("fast.status")["confirm"]
            if confirm["state"] != "running":
                break
        assert confirm["state"] == "done", confirm
        stream = confirm["streams"][0]
        # The flow the preview holds: the speed over the opening as meshed. The implicit mesher
        # rounds the box's edges, so the flat face is a little under the 20 mm square (98 % here).
        assert stream["flow"] == pytest.approx(frame["streams"][0]["flow"], rel=1e-6)
        assert stream["flow"] == pytest.approx(0.01 * 0.02 * 0.02, rel=0.05)
        assert stream["flow_out"] == pytest.approx(stream["flow"], rel=1e-6)
        assert stream["dp"] > 0.0
        assert any(r["figure"] == "dp" for r in confirm["comparison"])
    finally:
        session.execute("fast.stop")
        GeometryStore.of(session).close()
