"""The Parameters window's commands (ADR-0065)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from stokes.api import Session
from stokes.errors import ValidationError

SIZE = "/mesh/settings.base_size"


@pytest.fixture
def session(tmp_path: Path) -> Session:
    made = Session()
    made.execute("project.new", path=str(tmp_path / "p.stokes"), name="p")
    made.execute("mesh.configure", values={"base_size": "2 [mm]"})
    return made


def _rows(session: Session) -> dict[str, dict[str, Any]]:
    return {r["name"]: r for r in session.execute("parameter.table")["parameters"]}


def _size(session: Session) -> Any:
    return session.require_project().get("/mesh/settings").params["base_size"]


def test_the_dimension_comes_from_the_value(session: Session) -> None:
    session.execute("parameter.define", name="L", value="80 [mm]")
    session.execute("parameter.define", name="half", value="L / 2")
    session.execute("parameter.define", name="U", value="2 [m/s]")
    session.execute("parameter.define", name="n", value=4)
    rows = _rows(session)
    assert [rows[k]["dimension"] for k in ("L", "half", "U", "n")] == [
        "length",
        "length",
        "velocity",
        "dimensionless",
    ]
    assert rows["half"]["value"] == pytest.approx(0.04)
    assert [u["label"] for u in rows["L"]["used_by"]] == ["half"]
    with pytest.raises(ValidationError, match="parameter 'x'"):
        session.execute("parameter.define", name="x", value="nowhere * 2")


def test_a_field_becomes_a_parameter_in_one_step(session: Session) -> None:
    top = session.undo.top
    made = session.execute("parameter.promote", parameter=SIZE, name="cell")
    assert session.undo.steps_since(top) == 1
    assert made["name"] == "cell"
    row = _rows(session)["cell"]
    assert row["value"] == pytest.approx(0.002)
    assert row["used_by"][0]["parameter"] == SIZE
    assert row["changes"] == "mesh"
    session.execute("parameter.assign", values={"cell": "3 [mm]"})
    assert _size(session).value == pytest.approx(0.003)
    with pytest.raises(ValidationError, match="already follows the parameter cell"):
        session.execute("parameter.promote", parameter=SIZE)
    session.execute("history.undo")
    session.execute("history.undo")
    assert "cell" not in _rows(session)
    assert _size(session).expr in (None, "2 [mm]")


def test_an_unnamed_one_is_called_after_its_field(session: Session) -> None:
    made = session.execute("parameter.promote", parameter=SIZE)
    assert made["name"] == "settings_base_size"


def test_removing_one_keeps_what_followed_it(session: Session) -> None:
    session.execute("parameter.define", name="L", value="80 [mm]")
    session.execute("parameter.define", name="half", value="L / 2")
    session.execute("parameter.set", node="/mesh/settings", name="base_size", value="half / 10")
    out = session.execute("parameter.remove", name="half")
    assert out["kept_values"] == [SIZE]
    assert _size(session).value == pytest.approx(0.004)
    assert set(_rows(session)) == {"L"}
    session.execute("history.undo")
    assert _size(session).expr == "half / 10"


def test_renaming_one_rewrites_what_uses_it(session: Session) -> None:
    session.execute("parameter.define", name="L", value="80 [mm]")
    session.execute("parameter.define", name="L2", value="L / 2 + L")
    top = session.undo.top
    assert session.execute("parameter.rename", name="L", new_name="run")["rewritten"] == 1
    rows = _rows(session)
    assert rows["L2"]["expression"] == "run / 2 + run"
    assert rows["L2"]["status"] != "failed"
    assert session.undo.steps_since(top) == 1
    session.execute("history.undo")
    assert _rows(session)["L2"]["expression"] == "L / 2 + L"


@pytest.mark.parametrize("reference", ["base_size", "/mesh/settings.nothing", "/nowhere.x"])
def test_what_is_not_a_quantity_is_refused(session: Session, reference: str) -> None:
    with pytest.raises(ValidationError, match="not a quantity"):
        session.execute("parameter.promote", parameter=reference)
