"""The advice on how to mesh a part (ADR-0071): what is measured, what follows, and the command."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from stokes.api import Session
from stokes.mesh.advice import advise, length_text, measure, volume_of
from stokes.mesh.errors import MeshInvalid
from stokes.mesh.review import what_next


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    return tmp_path


def prism(
    outline: list[tuple[float, float]], cuts: list[tuple[int, int, int]], height: float
) -> Any:
    """A closed body from an outline, with a copy of its points for every face, as CAD gives."""
    n = len(outline)
    low = [(x, y, 0.0) for x, y in outline]
    high = [(x, y, height) for x, y in outline]
    corners = [(low[i], low[k], low[j]) for i, j, k in cuts]
    corners += [(high[i], high[j], high[k]) for i, j, k in cuts]
    for i in range(n):
        j = (i + 1) % n
        corners += [(low[i], low[j], high[j]), (low[i], high[j], high[i])]
    points = np.array(corners, dtype=float).reshape(-1, 3)
    return points, np.arange(len(points)).reshape(-1, 3)


def box(x: float, y: float, z: float) -> Any:
    return prism([(0, 0), (x, 0), (x, y), (0, y)], [(0, 1, 2), (0, 2, 3)], z)


def sphere(radius: float, n: int = 40) -> Any:
    u = np.linspace(0, np.pi, n)
    v = np.linspace(0, 2 * np.pi, 2 * n)
    points = np.array(
        [[np.sin(a) * np.cos(b), np.sin(a) * np.sin(b), np.cos(a)] for a in u for b in v]
    )
    w = 2 * n
    quads = [(i * w + j, i * w + j + 1) for i in range(n - 1) for j in range(w - 1)]
    tris = [t for a, b in quads for t in ((a, a + w, b), (b, a + w, b + w))]
    return points * radius, np.array(tris)


# ------------------------------------------------------------------------------- what is measured


def test_a_duct_is_read_as_one() -> None:
    shape = measure(*box(0.02, 0.01, 0.2))
    assert shape.closed and shape.volume == pytest.approx(4e-5)
    assert shape.sweep == pytest.approx(0.2) and shape.direction is not None
    assert abs(shape.direction[2]) == pytest.approx(1.0)
    # Straight across from each wall it is 10 or 20 mm wide, weighted by the walls' area
    assert shape.passage == pytest.approx(0.01) and shape.narrowest == pytest.approx(0.01)
    assert shape.bend is None


def test_a_ball_bends_and_is_not_swept() -> None:
    shape = measure(*sphere(0.05))
    assert shape.closed and shape.sweep is None
    assert shape.bend == pytest.approx(0.05, rel=0.1)
    assert shape.passage == pytest.approx(0.1, rel=0.05)
    assert volume_of(*sphere(0.05)) == pytest.approx(4 / 3 * np.pi * 0.05**3, rel=0.01)


def two_rooms(height: float) -> Any:
    """Two rooms of 1 x 1 m with a passage of 1 x 0.1 m between them."""
    outline = [(0, 0), (1, 0), (1, 0.45), (2, 0.45), (2, 0), (3, 0)]
    outline += [(3, 1), (2, 1), (2, 0.55), (1, 0.55), (1, 1), (0, 1)]
    cuts = [(0, 1, 2), (0, 2, 9), (0, 9, 10), (0, 10, 11), (2, 3, 8), (2, 8, 9)]
    cuts += [(5, 6, 7), (5, 7, 8), (5, 8, 3), (5, 3, 4)]
    return prism(outline, cuts, height)


def test_a_narrow_passage_between_two_rooms_is_found() -> None:
    shape = measure(*two_rooms(0.5))
    assert shape.volume == pytest.approx(1.05)
    assert shape.narrowest == pytest.approx(0.1) and shape.passage == pytest.approx(0.5)


def test_a_missing_face_is_an_open_surface() -> None:
    points, triangles = box(0.02, 0.01, 0.2)
    assert measure(points, triangles[2:]).open_edges == 4


# --------------------------------------------------------------------------------- what follows


def test_a_duct_is_swept_and_a_plate_through_its_thickness() -> None:
    def wedge(height: float) -> Any:
        return prism([(0, 0), (0.02, 0), (0.006, 0.007)], [(0, 1, 2)], height)

    duct = advise(measure(*wedge(0.2)))
    assert duct.mesher == "swept" and 10 <= duct.values["sweep_layers"] <= 400
    assert "one outline" in " ".join(duct.because).lower()
    plate = advise(measure(*wedge(0.001)))
    assert plate.mesher == "swept" and "plate" in " ".join(plate.because)


def test_a_body_with_square_faces_gets_one_regular_grid() -> None:
    for body in (box(0.02, 0.01, 0.2), two_rooms(0.05)):
        shape = measure(*body)
        assert shape.square and advise(shape).mesher == "structured"
    # Turned, it is still square; without StokesMesh nothing on the host makes such a grid
    points, triangles = two_rooms(0.5)
    a = 0.4
    turned = points @ np.array([[np.cos(a), np.sin(a), 0], [-np.sin(a), np.cos(a), 0], [0, 0, 1]])
    assert measure(turned, triangles).square
    assert advise(shape, stokesmesh=False).mesher == "snappy"
    assert not measure(*sphere(0.05)).square


def test_a_bent_shape_gets_hexahedra_that_follow_it() -> None:
    advice = advise(measure(*sphere(0.05)), detail="coarse")
    # Another way to go only where the host has it (ADR-0072)
    assert "filled" not in [i["mesher"] for i in advice.instead]
    assert "filled" in [i["mesher"] for i in advise(measure(*sphere(0.05)), fills=True).instead]
    assert advice.mesher == "cfmesh" and advice.values["curvature_angle"] == 15.0
    assert advice.values["improve_mesh"] is True and advice.instead


def test_an_open_surface_is_wrapped() -> None:
    points, triangles = box(0.02, 0.01, 0.2)
    advice = advise(measure(points, triangles[2:]))
    assert advice.values["surface_step"] == "wrap"
    without = advise(measure(points, triangles[2:]), stokesmesh=False)
    assert "surface_step" not in without.values and "geometry.check" in " ".join(without.because)


def test_nothing_is_suggested_that_the_host_cannot_do() -> None:
    from stokes.mesh.controls import controls_of

    for body in (box(0.02, 0.01, 0.2), sphere(0.05)):
        advice = advise(measure(*body), stokesmesh=False)
        assert advice.mesher == "snappy" and advice.missing
        assert controls_of({"base_size": 0.001, **_plain(advice.values)}) == {}


def _plain(values: dict[str, Any]) -> dict[str, Any]:
    """The values with their lengths as numbers, as the snapshot reads them."""
    return {
        k: float(v.split()[0]) / 1000 if isinstance(v, str) and "[mm]" in v else v
        for k, v in values.items()
    }


def test_several_bodies_are_meshed_together() -> None:
    advice = advise(measure(*box(0.02, 0.01, 0.2)), regions=3)
    assert advice.mesher == "snappy" and "3 bodies" in " ".join(advice.because)


def test_a_large_part_gets_larger_cells_instead_of_too_many() -> None:
    advice = advise(measure(*box(10.0, 10.0, 0.05)), detail="fine")
    assert advice.cells < 3e7
    more = advise(measure(*box(0.02, 0.01, 0.2)), detail="fine")
    less = advise(measure(*box(0.02, 0.01, 0.2)), detail="coarse")
    assert more.cells > 4 * less.cells


def test_lengths_are_written_for_people() -> None:
    assert [length_text(x) for x in (0.0123456, 0.00071234, 1.5, 3.2e-6)] == [
        "12 [mm]",
        "0.71 [mm]",
        "1500 [mm]",
        "0.0032 [mm]",
    ]


# --------------------------------------------------------------------------------- the commands


def _case(home: Path) -> tuple[Session, str]:
    from stokes.geometry.store import GeometryStore
    from tests.test_project_save_as_portability import box as cad_box
    from tests.test_project_save_as_portability import write_brep

    source = write_brep(cad_box(10.0, 20.0, 200.0), home / "part.brep")
    session = Session()
    session.execute("project.new", name="demo")
    part = str(session.execute("geometry.import", path=str(source), units="mm")["id"])
    assert GeometryStore.of(session).wait(part, timeout=180), "the import did not finish"
    return session, part


def test_the_advice_can_be_read_applied_and_undone(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from stokes.api.commands import mesh_advice
    from stokes.mesh.snapshot import snapshot_for

    monkeypatch.setattr(mesh_advice, "_has_stokesmesh", lambda _ctx: True)
    session, part = _case(home)
    before = session.require_project().find("/mesh/settings")
    kept = None if before is None else dict(before.params)
    advice = session.execute("mesh.advise")
    assert advice["mesher"] == "structured" and advice["applied"] is False
    assert advice["measured"]["swept_length"] == pytest.approx(0.2)
    now = session.require_project().find("/mesh/settings")
    assert (None if now is None else dict(now.params)) == kept, "asking changed the project"

    session.execute(advice["do"]["command"], **advice["do"]["params"])
    settings = session.require_project().find("/mesh/settings")
    assert settings is not None and settings.params["domain_part"] == part
    assert snapshot_for(session, settings).mesher == "structured", "the advice cannot be meshed"
    assert session.execute("mesh.advise", detail="fine", apply=True)["applied"] is True
    fine = settings.params["base_size"]
    session.execute("history.undo")
    assert settings.params["base_size"] != fine


def test_what_cannot_be_advised_on_says_why(home: Path) -> None:
    session = Session()
    session.execute("project.new", name="demo")
    for params, code in (({}, "mesh.no_domain"), ({"detail": "best"}, "mesh.invalid")):
        with pytest.raises(MeshInvalid) as caught:
            session.execute("mesh.advise", **params)
        assert caught.value.details["code"] == code


def _result(quality: dict[str, Any], **meta: Any) -> Any:
    return SimpleNamespace(params={"state": "done", "quality": quality}, meta=meta)


def test_a_good_mesh_needs_nothing_and_a_bad_one_says_what() -> None:
    good = {"max_non_ortho": 40.0, "max_skewness": 1.0, "max_aspect_ratio": 5.0, "mesh_ok": True}
    settings = SimpleNamespace(params={})
    assert what_next(_result(good), settings) == []
    lost = what_next(_result(good, volume_share=47.3), settings)
    assert "47 %" in lost[0]["problem"] and lost[0]["do"]["params"]["values"]["gap_cells"] == 5
    bent = what_next(_result({**good, "max_skewness": 9.0}), settings)
    assert bent[0]["do"]["params"]["values"] == {"improve_mesh": True}
    again = SimpleNamespace(params={"improve_mesh": True})
    assert (
        "gap_cells"
        in what_next(_result({**good, "max_skewness": 9.0}), again)[0]["do"]["params"]["values"]
    )


def test_the_guide_names_real_commands_and_settings() -> None:
    import re

    from stokes.api.registry import registry as commands
    from stokes.model import registry as nodes

    text = Path("docs/agents/meshing.md").read_text(encoding="utf-8")
    names = {
        p.name for kind in ("mesh_settings", "part", "boundary") for p in nodes.get(kind).params
    }
    table = text.split("| You want | Set |")[1].split("\n\n")[0]
    for word in re.findall(r"`([a-z_]+)[`:]", table):
        assert word in names, word
    known = (
        {str(getattr(c, "name", c)) for c in commands.all()} if hasattr(commands, "all") else set()
    )
    for word in set(re.findall(r"`((?:mesh|setup)\.[a-z_]+)`", text)) - {
        "mesh.done",
        "mesh.failed",
    }:
        assert not known or word in known, word
