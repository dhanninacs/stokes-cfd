"""`project.locate`: a dropped project is found by its name and its exact project.json."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from stokes.api import Session
from stokes.errors import ValidationError


@pytest.fixture
def made(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Session, Path, str]:
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("STOKES_USER_HOME", str(tmp_path / "user"))
    session = Session()
    session.execute("project.new", name="duct", path=str(tmp_path / "a" / "duct"))
    session.execute("project.save")
    folder = Path(str(session.project_path))
    digest = hashlib.sha256((folder / "project.json").read_bytes()).hexdigest()
    return session, folder, digest


def test_a_known_project_is_found_by_its_contents(made: tuple[Session, Path, str]) -> None:
    session, folder, digest = made
    reply = session.execute("project.locate", name="duct.stokes", sha256=digest)
    assert reply == {"paths": [str(folder.resolve())]}


def test_another_project_of_the_same_name_is_not_opened(made: tuple[Session, Path, str]) -> None:
    session, _folder, _digest = made
    other = hashlib.sha256(b"another duct").hexdigest()
    assert session.execute("project.locate", name="duct.stokes", sha256=other) == {"paths": []}


def test_the_name_and_the_digest_are_checked(made: tuple[Session, Path, str]) -> None:
    session, _folder, digest = made
    for name in ("", "..", "a/duct.stokes", "a\\duct.stokes"):
        with pytest.raises(ValidationError):
            session.execute("project.locate", name=name, sha256=digest)
    with pytest.raises(ValidationError):
        session.execute("project.locate", name="duct.stokes", sha256="xyz")
