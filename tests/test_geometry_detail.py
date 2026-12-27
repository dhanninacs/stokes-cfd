"""How finely a part's curved faces are cut: `geometry.surface_detail` (ADR-0070)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("OCP", reason="needs the cad extra (OCP)")

from stokes.api import Journal, Session, replay
from stokes.errors import ValidationError
from stokes.geometry import step
from stokes.geometry.opstore import OperationStore
from stokes.geometry.store import GeometryStore
from tests import geometry_fixtures as fx


@pytest.fixture
def session(tmp_path: Path) -> Iterator[Session]:
    session = Session(journal_path=tmp_path / "journal.jsonl")
    session.execute("project.new", name="detail", path=str(tmp_path / "detail"))
    yield session
    settled(session)
    GeometryStore.of(session).close()


def settled(session: Session) -> None:
    OperationStore.of(session).settle(180)
    assert GeometryStore.of(session).wait(timeout=180)


def flats(session: Session, path: str) -> int:
    """Different directions a cylinder's round side faces in."""
    import numpy as np

    node = session.require_project().get(path)
    mesh = GeometryStore.of(session).mesh(node.id)
    assert mesh is not None
    solid = mesh.solids[0]
    corners = np.asarray(solid.positions, dtype=float)[np.asarray(solid.indices).reshape(-1, 3)]
    normal = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    side = normal[np.abs(normal[:, 2]) < 1e-3 * np.linalg.norm(normal, axis=1)]
    angle = np.degrees(np.arctan2(side[:, 1], side[:, 0]))
    return len(np.unique(np.round(angle, 1) % 360.0))


def test_each_detail_halves_the_angle_and_quarters_the_distance() -> None:
    fine, finest = step.finer(step.FINE, "fine"), step.finer(step.FINE, "finest")
    assert fine.angular == pytest.approx(0.5 * step.FINE.angular)
    assert finest.linear == pytest.approx(step.FINE.linear / 16)
    assert step.finer(step.COARSE, "finest") is step.COARSE  # the first look stays quick
    assert step.finer(step.FINE, "standard") is step.FINE


def test_an_imported_part_is_cut_again_and_an_undo_takes_it_back(
    session: Session, tmp_path: Path
) -> None:
    source = fx.write_plain(fx.cylinder(5.0, 40.0), tmp_path / "pin.step")
    session.execute("geometry.import", path=str(source))
    settled(session)
    part = "/geometry/parts/pin"
    first = flats(session, part)
    basis = session.require_project().get(part).params["basis"]

    answer = session.execute("geometry.surface_detail", nodes=[part], detail="finest")
    assert answer["changed"] == [part]
    settled(session)
    assert flats(session, part) >= 3.5 * first
    # The same shape: its faces, and so its tags, are what they were
    assert session.require_project().get(part).params["basis"] == basis
    assert session.require_project().get(part).params["faces"] == 3

    session.execute("history.undo")
    settled(session)
    assert flats(session, part) == first
    session.execute("history.redo")
    settled(session)
    assert flats(session, part) >= 3.5 * first
    # Said again it changes nothing, and is no undo step
    assert session.execute("geometry.surface_detail", nodes=[part], detail="finest") == {
        "detail": "finest",
        "flats_round_a_circle": 240,
        "changed": [],
        "unchanged": [part],
        "cannot": [],
    }


def test_a_modelled_body_keeps_its_tags_and_a_rebuild_keeps_the_detail(
    session: Session, tmp_path: Path
) -> None:
    made = session.execute(
        "cad.build",
        features=[
            {
                "name": "pin",
                "type": "cylinder",
                "params": {"radius": "5 [mm]", "height": "40 [mm]"},
            }
        ],
    )
    settled(session)
    parts = [n for n in session.require_project().nodes() if n.type == "part"]
    assert made and len(parts) == 1
    part = parts[0]
    first = flats(session, part.path)
    session.execute("tag.create", name="end", members=[{"part": part.id, "faces": [0]}])
    session.execute("parameter.set", node=part.id, name="surface_detail", value="fine")
    settled(session)
    assert flats(session, part.path) >= 1.8 * first
    members = json.loads(session.require_project().get("/geometry/tags/end").params["members"])
    assert members[0]["faces"] == [[0, 0]]

    operation = str(part.params["derived"])
    session.execute("parameter.set", node=operation, name="radius", value="8 [mm]")
    settled(session)
    assert flats(session, part.path) >= 1.8 * first
    replayed = Session()
    replayed.execute("project.new", name="again")
    replay(replayed, Journal.read(tmp_path / "journal.jsonl")[1:])
    settled(replayed)
    again = [n for n in replayed.require_project().nodes() if n.type == "part"]
    assert again[0].params["surface_detail"] == "fine"
    assert flats(replayed, again[0].path) == flats(session, part.path)
    GeometryStore.of(replayed).close()


def test_the_exact_shape_gives_the_cell_its_curvature_asks_for() -> None:
    import math

    import numpy as np

    from stokes.geometry.curvature import curvature_sizes
    from stokes.geometry.errors import GeometryUnsupported

    angle = math.radians(15.0)
    assert len(curvature_sizes(fx.box(10.0, 20.0, 30.0), angle, 5.0, 0.05)) == 0
    rows = curvature_sizes(fx.cylinder(5.0, 40.0), angle, 5.0, 0.05)
    # An arc of 15 degrees at radius 5, on the round side and nowhere else
    assert np.allclose(rows[:, 3], 5.0 * angle)
    assert np.allclose(np.hypot(rows[:, 0], rows[:, 1]), 5.0)
    # No cell is missed: each at least half its size wide, so points half a size apart
    around = np.sort(np.unique(np.round(np.arctan2(rows[:, 1], rows[:, 0]), 6)))
    assert 5.0 * float(np.diff(around).max()) <= 0.5 * 5.0 * angle * 1.0001
    assert float(np.diff(np.unique(np.round(rows[:, 2], 6))).max()) <= 0.5 * 5.0 * angle * 1.0001
    # Too gentle to matter, and never below the smallest
    assert len(curvature_sizes(fx.cylinder(5.0, 40.0), angle, 1.0, 0.05)) == 0
    assert np.allclose(curvature_sizes(fx.cylinder(5.0, 40.0), angle, 5.0, 2.0)[:, 3], 2.0)
    with pytest.raises(GeometryUnsupported, match="too many small cells"):
        curvature_sizes(fx.cylinder(5.0, 40.0), angle, 5.0, 0.05, most=100)
    # A blade bends tightly at its nose alone: a radius of 1.1019 t^2 c, which is not stepped over
    from stokes.geometry.operations import load
    from stokes.geometry.operations.base import OpContext

    section = {"profile": "airfoil", "naca": "0012", "chord": 0.1, "depth": 0.01}
    blade = load("solid_sketch")(OpContext({**section, "method": "extrude"}, [])).outputs[0].shape
    nose = curvature_sizes(blade, angle, 4.0, 0.05)
    assert nose[:, 3].min() == pytest.approx(1.1019 * 0.12**2 * 100.0 * angle, rel=0.03)
    # A trimmed face gives no point where it has been cut away
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut

    cut = BRepAlgoAPI_Cut(
        fx.cylinder(5.0, 40.0), fx.box(20.0, 20.0, 60.0, at=(0.0, -10.0, -5.0))
    ).Shape()
    half = curvature_sizes(cut, angle, 5.0, 0.05)
    assert 0 < len(half) < len(rows) and float(half[:, 0].max()) <= 1e-6


def test_the_worker_gives_the_sizes_in_metres(session: Session, tmp_path: Path) -> None:
    import math

    source = fx.write_plain(fx.cylinder(5.0, 40.0), tmp_path / "pin.step")
    session.execute("geometry.import", path=str(source))
    settled(session)
    part = session.require_project().get("/geometry/parts/pin")
    rows = GeometryStore.of(session).curvature_sizes(part, math.radians(15.0), 0.005, 0.0001)
    assert len(rows) > 100
    assert rows[:, 3].max() == pytest.approx(0.005 * math.radians(15.0))
    assert rows[:, 2].max() < 0.04


def test_what_has_no_exact_shape_is_refused_with_the_reason(
    session: Session, tmp_path: Path
) -> None:
    corners = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)]
    faces = [(0, 2, 1), (0, 1, 3), (1, 2, 3), (0, 3, 2)]
    lines = ["solid tet"]
    for face in faces:
        lines += ["facet normal 0 0 0", "outer loop"]
        lines += ["vertex {} {} {}".format(*corners[i]) for i in face]
        lines += ["endloop", "endfacet"]
    source = tmp_path / "tet.stl"
    source.write_text("\n".join([*lines, "endsolid tet"]), encoding="ascii")
    session.execute("geometry.import", path=str(source), units="mm")
    settled(session)
    with pytest.raises(ValidationError, match="came from a mesh file"):
        session.execute("geometry.surface_detail", nodes=["/geometry/parts/tet"], detail="fine")
    with pytest.raises(ValidationError, match="detail is one of"):
        session.execute("geometry.surface_detail", nodes=["/geometry/parts/tet"], detail="best")


def test_a_mesh_waits_for_a_surface_being_made(
    session: Session, tmp_path: Path, monkeypatch: Any
) -> None:
    from stokes.api.commands.mesh import _wait_for_surfaces
    from stokes.mesh.errors import MeshInvalid

    source = fx.write_plain(fx.cylinder(5.0, 40.0), tmp_path / "pin.step")
    session.execute("geometry.import", path=str(source))
    settled(session)
    part = "/geometry/parts/pin"
    first = flats(session, part)

    class Context:
        pass

    ctx: Any = Context()
    ctx.session = session
    _wait_for_surfaces(ctx, True)  # nothing is being made
    session.execute("geometry.surface_detail", nodes=[part], detail="fine")
    with pytest.raises(MeshInvalid, match="'pin' is still being made"):
        _wait_for_surfaces(ctx, True)  # on the server's own thread nothing may wait
    _wait_for_surfaces(ctx, False)
    assert flats(session, part) >= 1.8 * first
