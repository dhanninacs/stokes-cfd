"""``boundary.set_many`` and ``boundary.copy``: one change to several boundaries, one undo step."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from stokes.api import Journal, Session, replay
from stokes.errors import StokesError
from stokes.physics.conditions import InvalidValue
from tests.selection_support import add_part, cube, new_session, part

AT = "/regions/fluid/boundaries"


@pytest.fixture
def session(tmp_path: Path) -> Session:
    """A cube with two inlets, an outlet and a wall."""
    made = new_session(tmp_path)
    body = add_part(made, "a", part(cube(0.01, (0, 0, 0), name="a")))
    made.execute("parameter.define", name="U_in", dimension="velocity", value="2 [m/s]")
    for face, name, kind, values in (
        (0, "hot", "velocity_inlet", {"velocity": "U_in * 2", "temperature": "350 [K]"}),
        (1, "cold", "velocity_inlet", {"velocity": "1 [m/s]"}),
        (2, "out", "pressure_outlet", {}),
        (3, "side", "wall", {}),
    ):
        made.execute(
            "boundary.assign",
            target=[{"part": body, "faces": [face]}],
            kind=kind,
            name=name,
            values=values,
        )
    return made


def params(session: Session, name: str) -> dict[str, Any]:
    return session.require_project().get(f"{AT}/{name}").params


def tree(session: Session) -> list[tuple[str, dict[str, Any]]]:
    return [(node.path, dict(node.params)) for node in session.require_project().nodes()]


def test_several_boundaries_take_one_value_in_one_undo_step(session: Session) -> None:
    done = session.execute(
        "boundary.set_many",
        boundaries=[f"{AT}/hot", f"{AT}/cold"],
        values={"temperature": "20 [degC]"},
    )
    assert [b["name"] for b in done["boundaries"]] == ["hot", "cold"]
    assert params(session, "hot")["temperature"].value == pytest.approx(293.15)
    assert params(session, "cold")["temperature"].value == pytest.approx(293.15)
    session.execute("history.undo")
    assert params(session, "hot")["temperature"].value == pytest.approx(350.0)
    assert params(session, "cold")["temperature"].value == pytest.approx(300.0)


def test_one_that_cannot_take_the_value_refuses_the_whole_change(session: Session) -> None:
    with pytest.raises(InvalidValue, match="out: a pressure outlet does not use velocity"):
        session.execute(
            "boundary.set_many",
            boundaries=[f"{AT}/cold", f"{AT}/out"],
            values={"velocity": "3 [m/s]"},
        )
    assert params(session, "cold")["velocity"].value == 1.0
    with pytest.raises(StokesError, match="must be positive"):
        session.execute(
            "boundary.set_many", boundaries=[f"{AT}/cold"], values={"velocity": "-3 [m/s]"}
        )


def test_a_kind_for_several(session: Session) -> None:
    session.execute(
        "boundary.set_many",
        boundaries=[f"{AT}/cold", f"{AT}/out"],
        kind="wall",
        values={"shear": "moving", "velocity_x": "1 [m/s]"},
    )
    for name in ("cold", "out"):
        assert params(session, name)["kind"] == "wall"
        assert params(session, name)["velocity_x"].value == 1.0


def test_a_copy_carries_the_kind_the_values_and_their_expressions(session: Session) -> None:
    tag = params(session, "side")["tag"]
    done = session.execute("boundary.copy", source=f"{AT}/hot", to=[f"{AT}/side", f"{AT}/hot"])
    assert [b["name"] for b in done["boundaries"]] == ["side"]
    side = params(session, "side")
    assert (side["kind"], side["tag"]) == ("velocity_inlet", tag)
    assert side["velocity"].expr == "U_in * 2" and side["velocity"].value == 4.0
    assert side["temperature"].value == 350.0
    session.execute("parameter.set", node="/physics/parameters/U_in", name="value", value="5 [m/s]")
    assert params(session, "side")["velocity"].value == 10.0


def test_a_copy_of_one_value_keeps_the_kind(session: Session) -> None:
    session.execute("boundary.copy", source=f"{AT}/hot", to=[f"{AT}/cold"], only=["temperature"])
    cold = params(session, "cold")
    assert cold["temperature"].value == 350.0 and cold["velocity"].value == 1.0
    with pytest.raises(InvalidValue, match="hot has no pressure to copy"):
        session.execute("boundary.copy", source=f"{AT}/hot", to=[f"{AT}/cold"], only=["pressure"])


def test_a_copy_carries_the_time_profile(session: Session) -> None:
    rows = [["0 [s]", "1 [m/s]"], ["1 [s]", "3 [m/s]"]]
    session.execute(
        "boundary.set_profile",
        boundary=f"{AT}/hot",
        parameter="velocity",
        profile={"form": "table", "rows": rows},
    )
    session.execute("boundary.copy", source=f"{AT}/hot", to=[f"{AT}/cold"])
    assert params(session, "cold")["profiles"] == params(session, "hot")["profiles"]


def test_both_replay_from_the_journal(session: Session) -> None:
    marker = session.require_project().get(f"{AT}/side").id
    session.execute("boundary.copy", source=f"{AT}/hot", to=[f"{AT}/side"])
    session.execute(
        "boundary.set_many", boundaries=[f"{AT}/side"], values={"temperature": "310 [K]"}
    )
    assert session.journal is not None
    records = list(Journal.read(session.journal.path))[-2:]
    assert [r["command"] for r in records] == ["boundary.copy", "boundary.set_many"]
    after = tree(session)
    for _ in records:
        session.execute("history.undo")
    assert session.require_project().get(marker).params["kind"] == "wall"
    replay(session, records)
    assert tree(session) == after
