"""A box's size and position are quantities: a parameter drives them, and the lists of numbers that
earlier versions stored are read as the same lengths."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("OCP")

from stokes.api import Session
from stokes.geometry.store import GeometryStore
from stokes.model.persist import migrate
from tests.operations_support import create_and_wait


@pytest.fixture
def session(tmp_path: Path) -> Iterator[Session]:
    made = Session()
    made.execute("project.new", path=str(tmp_path / "p.stokes"), name="p")
    yield made
    GeometryStore.of(made).close()


def _volume(info: dict[str, Any]) -> float:  # Any: JSON
    return float(info["report"]["check_after"]["volume"])


def test_a_named_parameter_drives_a_boxs_length(session: Session) -> None:
    info = create_and_wait(
        session, "primitive", [], {"shape": "box", "size": ["20 [mm]", 0.01, "5 [mm]"]}
    )
    assert _volume(info) == pytest.approx(1e-6, rel=1e-6)
    field = f"{info['path']}.size.x"
    session.execute("parameter.promote", parameter=field, name="long")
    row = session.execute("parameter.table")["parameters"][0]
    assert (row["name"], row["changes"]) == ("long", "shape")
    assert row["value"] == pytest.approx(0.02)
    session.execute("parameter.assign", values={"long": "30 [mm]"})
    node = session.require_project().get(info["id"])
    assert node.params["size.x"].value == pytest.approx(0.03)
    session.execute("operation.run", op=info["id"], wait=True)
    assert _volume(session.execute("operation.info", op=info["id"])) == pytest.approx(1.5e-6)


def test_a_project_of_an_earlier_version_keeps_its_box_and_need_not_be_built_again(
    session: Session, tmp_path: Path
) -> None:
    info = create_and_wait(
        session,
        "primitive",
        [],
        {"shape": "box", "size": [0.02, 0.01, 0.005], "position": [0.001, 0.0, 0.0]},
    )
    session.execute("project.save")
    file = tmp_path / "p.stokes" / "project.json"
    data = json.loads(file.read_text(encoding="utf-8"))
    data["schema_version"] = 3
    pending = [data["root"]]
    while pending:
        node = pending.pop()
        pending.extend(node.get("children", []))
        if node["type"] == "primitive":
            for name in ("size", "position"):
                node["params"][name] = [
                    node["params"].pop(f"{name}.{axis}")["value"] for axis in "xyz"
                ]
    file.write_text(json.dumps(data), encoding="utf-8")
    later = Session()
    later.execute("project.open", path=str(tmp_path / "p.stokes"))
    again = later.execute("operation.info", op=info["id"])
    params = later.require_project().get(info["id"]).params
    assert [params[f"size.{a}"].value for a in "xyz"] == [0.02, 0.01, 0.005]
    assert params["position.x"].value == 0.001
    assert "size" not in params and again["stale"] is False
    GeometryStore.of(later).close()


def test_a_list_that_is_not_three_numbers_is_left_for_the_nodes_own_check() -> None:
    node = {"type": "primitive", "params": {"size": [0.01, "x", 1], "position": [0.0]}}
    data = {"schema_version": 3, "root": {"type": "group", "children": [node]}}
    migrate(data)
    assert node["params"] == {"size": [0.01, "x", 1], "position": [0.0]}
