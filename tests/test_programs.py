"""Starting Stokes' own helper programs from source and from a compiled build (ADR-0009)."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from stokes import programs
from stokes.run import wsl_runner


@pytest.fixture
def compiled(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Look like a compiled build installed in ``tmp_path``."""
    mark = SimpleNamespace(containing_dir=str(tmp_path))
    monkeypatch.setattr(programs, "__compiled__", mark, raising=False)
    return tmp_path


def test_from_source_a_helper_is_a_python_module() -> None:
    assert programs.install_folder() is None
    assert programs.module_command("stokes.mcp.server") == [
        sys.executable,
        "-m",
        "stokes.mcp.server",
    ]


def test_a_compiled_build_starts_itself(compiled: Path) -> None:
    program, flag, module = programs.module_command("stokes.geometry.helpers")
    assert Path(program).parent == compiled
    assert Path(program).stem == "Stokes"
    assert (flag, module) == (programs.FLAG, "stokes.geometry.helpers")


def test_every_helper_has_a_main() -> None:
    import importlib

    for name in programs.MODULES:
        assert callable(importlib.import_module(name).main), name


def test_only_known_helpers_start() -> None:
    with pytest.raises(ValueError, match="not one of"):
        programs.module_command("http.server")
    assert programs.run_if_asked([programs.FLAG, "http.server"]) == 2
    assert programs.run_if_asked([programs.FLAG]) == 2


def test_an_ordinary_start_is_left_alone() -> None:
    assert programs.run_if_asked([]) is None
    assert programs.run_if_asked(["--project", programs.FLAG]) is None


def test_the_helper_gets_its_arguments(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str]] = []

    def main(argv: list[str]) -> int:
        seen.append(argv)
        return 3

    monkeypatch.setattr("stokes.fast.confirm_solver.main", main)
    from stokes.app.__main__ import main as app

    assert app([programs.FLAG, "stokes.fast.confirm_solver", "in", "out", "cpu"]) == 3
    assert seen == [["in", "out", "cpu"]]


def test_wsl_takes_the_agent_sources_beside_a_compiled_build(compiled: Path) -> None:
    assert wsl_runner._agent_roots() == [compiled / programs.REMOTE_AGENT]
