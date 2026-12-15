"""geometry.faces: a part's faces with centroid, normal and area in one call, filtered and paged.

An agent found a data hall's openings with three calls per face (tag.create, tag.anchor,
tag.delete): 330 calls for 110 faces. This is the one-call replacement. Synthetic cubes, no OCP.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from stokes.errors import ValidationError
from tests.selection_support import add_part, cube, new_session, part


@pytest.fixture
def box(tmp_path: Path):  # type: ignore[no-untyped-def]
    """A 10 mm cube from the origin to (10, 10, 10) mm."""
    session = new_session(tmp_path)
    ref = add_part(session, "a", part(cube(0.01, name="a")))
    return session, ref


def test_every_face_with_its_numbers(box) -> None:  # type: ignore[no-untyped-def]
    session, ref = box
    reply = session.execute("geometry.faces", part=ref)
    assert reply["total"] == 6 and reply["count"] == 6
    assert [f["id"] for f in reply["faces"]] == list(range(6))
    for face in reply["faces"]:
        assert face["area"] == pytest.approx(1e-4, rel=1e-6)
        assert sum(n * n for n in face["normal"]) == pytest.approx(1.0, rel=1e-6)
    assert reply["members"] == [{"part": reply["part"], "faces": list(range(6))}]


def test_a_direction_finds_one_face_and_its_members_make_a_tag(box) -> None:  # type: ignore[no-untyped-def]
    session, ref = box
    reply = session.execute("geometry.faces", part=ref, where={"normal": [-1, 0, 0]})
    assert reply["count"] == 1
    face = reply["faces"][0]
    assert face["normal"][0] == pytest.approx(-1.0)
    tag = session.execute("tag.create", name="inlet", members=reply["members"])
    assert tag["id"]


def test_a_box_on_the_centroid_and_a_sort(box) -> None:  # type: ignore[no-untyped-def]
    session, ref = box
    high = session.execute(
        "geometry.faces", part=ref, where={"box": {"min": [-1, 0.009, -1], "max": [1, 1, 1]}}
    )
    assert high["count"] == 1 and high["faces"][0]["centroid"][1] > 0.009
    by_x = session.execute("geometry.faces", part=ref, sort="x")
    xs = [f["centroid"][0] for f in by_x["faces"]]
    assert xs == sorted(xs)


@pytest.mark.parametrize("end", ["x_min", "x_max", "y_min", "y_max", "z_min", "z_max"])
def test_the_filter_by_end_is_the_at_of_the_answer(box, end) -> None:  # type: ignore[no-untyped-def]
    session, ref = box
    every = session.execute("geometry.faces", part=ref)["faces"]
    found = session.execute("geometry.faces", part=ref, where={"at": end})
    assert [f["id"] for f in found["faces"]] == [f["id"] for f in every if end in f["at"]]
    assert found["count"] == 1


def test_an_area_range_takes_quantities(box) -> None:  # type: ignore[no-untyped-def]
    """Each face of the 10 mm cube is 100 mm2 (1e-4 m2)."""
    session, ref = box

    def count(**where: object) -> int:
        return int(session.execute("geometry.faces", part=ref, where=where)["count"])

    assert count(area_min="99 [mm^2]", area_max="1.01 cm^2") == 6
    assert count(area_min="101 mm^2") == 0
    assert count(area_min=9.9e-5) == 6


def test_paging(box) -> None:  # type: ignore[no-untyped-def]
    session, ref = box
    first = session.execute("geometry.faces", part=ref, limit=4)
    rest = session.execute("geometry.faces", part=ref, limit=4, offset=4)
    assert [f["id"] for f in first["faces"]] + [f["id"] for f in rest["faces"]] == list(range(6))
    assert first["count"] == rest["count"] == 6


@pytest.mark.parametrize(
    "params",
    [
        {"where": {"color": "red"}},
        {"where": {"normal": [0, 0, 0]}},
        {"where": {"box": {"min": [0, 0, 0]}}},
        {"where": {"at": "left"}},
        {"where": {"at": ["x_min"]}},
        {"where": {"area_min": "5 [mm]"}},
        {"where": {"area_max": -1}},
        {"where": {"area_min": None}},
        {"sort": "colour"},
        {"limit": 0},
    ],
)
def test_bad_requests_are_refused(box, params) -> None:  # type: ignore[no-untyped-def]
    session, ref = box
    with pytest.raises(ValidationError):
        session.execute("geometry.faces", part=ref, **params)


def test_a_body_of_separate_faces_measures_whole_and_closed(tmp_path: Path) -> None:
    """A CAD import gives each face its own vertices: the box is closed all the same."""
    pytest.importorskip("OCP")
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox

    from tests.selection_support import tessellated

    session = new_session(tmp_path)
    shape = BRepPrimAPI_MakeBox(20.0, 10.0, 10.0).Shape()
    ref = add_part(session, "box", part(tessellated(shape)))
    measured = session.execute("geometry.measure", part=ref)
    assert measured["volume"] == pytest.approx(2000e-9, rel=1e-6)
    assert measured["area"] == pytest.approx(1000e-6, rel=1e-6)
    assert measured["centroid"] == pytest.approx([0.01, 0.005, 0.005], rel=1e-6)
    assert measured["closed"] is True


def test_a_pick_measures_one_face_several_or_whole_bodies(box) -> None:  # type: ignore[no-untyped-def]
    session, ref = box
    low = session.execute("geometry.faces", part=ref, where={"normal": [-1, 0, 0]})["members"]
    one = session.execute("geometry.measure_selection", members=low)
    assert one["faces"] == 1 and one["flat"] is True and one["volume"] is None
    assert one["normal"] == pytest.approx([-1, 0, 0]) and one["area"] == pytest.approx(1e-4)
    assert one["centroid"] == pytest.approx([0, 0.005, 0.005], abs=1e-9)
    two = session.execute("geometry.measure_selection", members=[{"part": ref, "faces": [[0, 1]]}])
    assert two["faces"] == 2 and two["area"] == pytest.approx(2e-4) and two["normal"] is None
    body = session.execute("geometry.measure_selection", members=[{"part": ref, "faces": "all"}])
    assert body["volume"] == pytest.approx(1e-6) and body["closed"] is True
    assert body["area"] == pytest.approx(6e-4) and body["faces"] == 6
    with pytest.raises(ValidationError):
        session.execute("geometry.measure_selection", members=[])


def test_an_open_surface_is_not_closed() -> None:
    import numpy as np

    from stokes.geometry.measure import measure

    points = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], dtype=np.float32)
    faces = np.array([[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]])
    soup = points[faces].reshape(-1, 3), np.arange(12).reshape(-1, 3)
    assert measure([soup]).closed is True
    assert measure([(soup[0][:9], soup[1][:3])]).closed is False


def test_a_measurement_reads_in_the_project_s_units(box) -> None:  # type: ignore[no-untyped-def]
    session, ref = box
    session.execute("project.set_units", system="mm")
    shown = session.execute("geometry.measure", part=ref)["displays"]
    assert shown == {"volume": "1000 mm**3", "area": "600 mm**2", "centroid": "5, 5, 5 mm"}
