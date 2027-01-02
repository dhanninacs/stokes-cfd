"""A mesh that leaves out a body the simulation has says so, with the switch that takes it in."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from stokes.api import Session
from stokes.mesh.left_out import left_out, said
from stokes.mesh.model import SETTINGS_PATH
from stokes.mesh.precheck import _solids_not_meshed
from tests.conjugate_support import two_channel_session


@pytest.fixture
def session(tmp_path: Path) -> Session:
    return two_channel_session(tmp_path)


def names(session: Session) -> list[str]:
    return sorted(str(part.name) for part in left_out(session.require_project()))


def words(session: Session, mesher: str, **values: Any) -> str:
    session.execute("mesh.configure", mesher=mesher, values=values)
    return said(session.require_project(), mesher)


def test_snappy_takes_every_body(session: Session) -> None:
    assert words(session, "snappy", domain="part") == ""


def test_one_body_meshers_say_who_is_missing_and_what_takes_them_in(session: Session) -> None:
    text = words(session, "swept", domain="part")
    assert len(names(session)) == 2, "two channels and a block, and the domain's is meshed"
    assert all(name in text for name in names(session)) and "separate_bodies" in text
    assert words(session, "swept", separate_bodies=True) == ""
    assert "shared_faces" in words(session, "filled", separate_bodies=False)
    assert words(session, "filled", shared_faces=True) == ""


def test_a_mesher_without_a_switch_names_those_that_take_all(session: Session) -> None:
    assert "snappyHexMesh" in words(session, "structured", domain="part")


def test_a_box_round_the_bodies_leaves_nothing_out(session: Session) -> None:
    assert words(session, "swept", domain="box") == ""


def test_the_check_before_the_mesh_warns(session: Session) -> None:
    words(session, "cfmesh", domain="part")
    project = session.require_project()
    settings = project.get(SETTINGS_PATH)
    snap = SimpleNamespace(mesher="cfmesh", domain_part=settings.params["domain_part"])
    (found,) = _solids_not_meshed(project, settings, snap)
    assert found["code"] == "mesh.body_left_out" and found["severity"] == "warn"
    assert len(found["nodes"]) == 2
    words(session, "snappy")
    codes = {f["code"] for f in session.execute("mesh.precheck")["findings"]}
    assert not codes & {"mesh.body_left_out", "mesh.solid_not_meshed"}
