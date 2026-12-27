"""`compare.*`: a mesh and a run at one plane, side by side, in the app and as a page to send."""

from __future__ import annotations

import base64
import json
import re
import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from stokes.api import Session
from stokes.errors import StokesError, ValidationError
from stokes.post.side_by_side import Side, check_stops, page, value_range
from stokes.run.store import RunStore
from tests.test_mesh_section import _reply
from tests.test_results_routes import (
    MESH_ID,
    PART_ID,
    TOKEN,
    FakeRunner,
    client_of,
    collected,
    patch_arrays,
    quad,
)


@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Session:
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setattr("stokes.run.pressure.density_used", lambda _snap: 0.0)
    made = Session()
    made.execute("project.new", name="duct")
    return made


@pytest.fixture
def run(session: Session, monkeypatch: pytest.MonkeyPatch) -> str:
    """A finished run whose host cuts meshes too; the mesh it ran on is still there."""
    fake = FakeRunner()
    before = fake.call

    def call(method: str, timeout: float = 60.0, **params: Any) -> Any:
        if method == "mesh.cut":
            fake.calls.append((method, params))
            return _reply()
        return before(method, timeout=timeout, **params)

    monkeypatch.setattr(fake, "call", call)
    found = str(collected(session, fake, monkeypatch)["run"])
    session.project.set_param(MESH_ID, "job", "j_" + "a" * 12)
    session.project.set_param(MESH_ID, "mesher", "cfmesh_poly")
    session.project.set_param(MESH_ID, "cells", 1234)
    session.project.set_param(PART_ID, "bbox", [0.0, 0.0, 0.0, 0.004, 0.02, 0.03])
    # A cut at any plane is the run's own artifact: what is tested here is what becomes of it.
    store = RunStore.of(session)
    monkeypatch.setattr(store, "slice_artifact_for", lambda r, _plane: store._run_fields(r))
    return found


def ask(session: Session, name: str, **params: Any) -> dict[str, Any]:
    """The command's answer once its cuts are in."""
    for _ in range(300):
        found: dict[str, Any] = session.execute(name, **params)
        if found["state"] != "cutting":
            return found
        time.sleep(0.01)
    raise AssertionError("the cut never came")


def read(text: str, kind: str) -> Any:
    return np.frombuffer(base64.b64decode(text), dtype=kind)


def test_the_sources_are_the_finished_meshes_and_runs(session: Session, run: str) -> None:
    found = session.execute("compare.sources")
    assert [m["id"] for m in found["meshes"]] == [MESH_ID]
    assert found["meshes"][0]["active"] is True
    assert "1,234 cells" in found["meshes"][0]["label"]
    assert [r["id"] for r in found["runs"]] == [run]
    assert found["box"] == [0.0, 0.0, 0.0, 0.004, 0.02, 0.03]
    assert {"U", "p"} <= {f["name"] for f in found["runs"][0]["fields"]}


def test_a_run_is_cut_flat_and_a_vector_is_its_length(session: Session, run: str) -> None:
    first = session.execute("compare.cut", source=run, axis="x", offset="2 [mm]", field="U")
    assert first["state"] in ("cutting", "ready")
    cut = ask(session, "compare.cut", source=run, axis="x", offset="2 [mm]", field="U")
    assert cut["offset"] == pytest.approx(0.002)
    # Across is y and up is z, for a plane normal to x.
    assert read(cut["points"], "<f4").reshape(-1, 2) == pytest.approx(np.array(quad(0.0))[:, 1:])
    expected = np.linalg.norm(patch_arrays(3.0)["U"], axis=1)
    assert read(cut["values"], "<f4") == pytest.approx(expected)
    assert cut["range"] == pytest.approx([expected.min(), expected.max()])


def test_a_mesh_is_cut_with_its_regions(session: Session, run: str) -> None:
    cut = ask(session, "compare.cut", source=MESH_ID, axis="z", offset=0.0)
    assert cut["names"] == ["hot", "plate"]
    assert list(read(cut["regions"], "|u1")) == [0, 1]
    assert cut["values"] == "" and cut["range"] is None
    assert cut["note"] == "1 cell on this plane"


def test_the_plane_is_the_models_middle_when_none_is_given(session: Session, run: str) -> None:
    assert ask(session, "compare.cut", source=run, axis="y")["offset"] == pytest.approx(0.01)


@pytest.mark.parametrize(
    ("params", "code"),
    [
        ({"axis": "w"}, "compare.invalid"),
        ({"offset": "3 [kg]"}, None),
        ({"offset": float("nan")}, "compare.invalid"),
        ({"offset": True}, "compare.invalid"),
        ({"source": "nothing"}, "compare.unknown"),
        ({"field": "vorticity"}, "compare.invalid"),
    ],
)
def test_what_cannot_be_cut_is_refused(
    session: Session, run: str, params: dict[str, Any], code: str | None
) -> None:
    with pytest.raises(StokesError) as caught:
        ask(session, "compare.cut", **{"source": run, "axis": "x", "offset": 0.0, **params})
    assert code is None or caught.value.code == code


def test_a_host_that_cannot_cut_says_so(
    session: Session, run: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(RunStore.of(session), "slice_artifact_for", lambda *_a: None)
    with pytest.raises(StokesError) as caught:
        ask(session, "compare.cut", source=run, axis="x", offset=0.001)
    assert caught.value.code == "compare.no_cut"


def data_of(html: str) -> dict[str, Any]:
    found = re.search(r'<script type="application/json" id="data">(.*?)</script>', html, re.S)
    assert found is not None
    data: dict[str, Any] = json.loads(found.group(1))
    return data


def test_the_page_holds_both_and_loads_nothing(session: Session, run: str) -> None:
    name = "duct </script><b>"
    made = ask(
        session,
        "compare.page",
        sources=[run, MESH_ID],
        axis="x",
        offset="1.5 [mm]",
        field="p",
        title=name,
    )
    html = Path(made["path"]).read_text(encoding="utf-8")
    assert made["bytes"] == Path(made["path"]).stat().st_size
    data = data_of(html)
    assert [s["id"] for s in data["sides"]] == [run, MESH_ID]
    assert data["plane"] == "Cut at x = 1.5 mm"
    assert (data["low"], data["high"], data["field"]) == (0.0, 9.0, "pressure")
    # The title is text: it neither ends the data block nor makes an element.
    assert data["title"] == name
    assert html.count("<script") == 2 and "<b>" not in html
    assert "default-src 'none'" in html
    assert not re.search(r"(src|href)=|https?://|fetch\(|import\s", html)


def test_the_page_downloads(session: Session, run: str) -> None:
    client = client_of(session)
    headers = {"X-Stokes-Token": TOKEN}
    assert client.get("/api/compare/page", headers=headers).status_code == 404
    ask(session, "compare.page", sources=[run], axis="x", offset=0.0)
    reply = client.get("/api/compare/page", headers=headers)
    assert reply.status_code == 200
    assert "attachment" in reply.headers["content-disposition"]
    assert client.get("/api/compare/page").status_code == 401


@pytest.mark.parametrize(
    "params",
    [
        {"sources": []},
        {"sources": [f"r{i}" for i in range(9)]},
        {"low": 1.0},
        {"low": 2.0, "high": 1.0},
        {"colours": ["red", "blue"]},
    ],
)
def test_a_page_that_makes_no_sense_is_refused(
    session: Session, run: str, params: dict[str, Any]
) -> None:
    with pytest.raises(ValidationError) as caught:
        session.execute("compare.page", **{"sources": [run], "axis": "x", "offset": 0.0, **params})
    assert caught.value.code == "compare.invalid"


def a_side(values: list[float] | None, name: str = "a") -> Side:
    return Side(
        id=name,
        label=name,
        note="",
        points=np.array([[0, 0], [1, 0], [0, 1]], dtype="<f4"),
        triangles=np.array([[0, 1, 2]], dtype="<u4"),
        edges=np.array([[0, 1]], dtype="<u4"),
        values=None if values is None else np.array(values, dtype="<f4"),
    )


def test_one_scale_for_both_ignores_what_has_no_value() -> None:
    sides = [a_side([1.0, float("nan"), 2.0]), a_side([5.0, 3.0, 4.0]), a_side(None)]
    assert value_range(sides) == (1.0, 5.0)
    assert value_range([a_side(None), a_side([float("nan")] * 3)]) is None


def test_a_name_like_a_placeholder_is_only_a_name() -> None:
    html = page([a_side(None)], title="%DATA% & %DRAWING%", plane="z")
    assert "<title>%DATA% &amp; %DRAWING%</title>" in html
    assert data_of(html)["title"] == "%DATA% & %DRAWING%"


def test_colours_are_checked() -> None:
    assert check_stops(["#000000", "#FFffff"]) == ("#000000", "#FFffff")
    for bad in (["#000000"], "#000000", ["#000000", "url(x)"]):
        with pytest.raises(ValidationError):
            check_stops(bad)


def test_a_mesh_of_one_region_is_coloured_by_what_its_cells_are() -> None:
    from stokes.run.side_cuts import LAYER_FILLS, SHAPE_FILLS, _by_type

    shapes, layers = (np.array(v, dtype="uint8") for v in ([4, 4, 4, 1, 0], [1, 2, 3, 0, 0]))
    numbers, fills = _by_type(shapes, layers)
    assert [fills[n] for n in numbers] == [
        LAYER_FILLS[0], LAYER_FILLS[5], LAYER_FILLS[-1], SHAPE_FILLS[1], SHAPE_FILLS[0],
    ]  # fmt: skip
    # The drawing has room for sixteen
    assert len(fills) == 16
    alone, _ = _by_type(np.array([4], dtype="uint8"), np.array([1], dtype="uint8"))
    assert alone.tolist() == [len(SHAPE_FILLS)]
