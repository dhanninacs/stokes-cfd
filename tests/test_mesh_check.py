"""StokesMesh's own mesh check in the place of `checkMesh` (`mesh_check`, ADR-0070)."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any

import pytest

from stokes.mesh.controls import with_check
from stokes_agent import engine_env
from stokes_agent.engine_env import EngineEnv
from stokes_agent.flags import ARGV_PATTERNS
from stokes_agent.parsers.checkmesh import parse_checkmesh
from tests.test_mesh_service import GOOD_REPORT, FakeRunner, make, settle

LOGS = Path(__file__).parent / "fixtures" / "of14" / "logs"


def host_with(fake: FakeRunner, has: Any) -> None:
    """Make the fake host's install say whether it has the check, and report under the step run."""
    real = fake.call

    def call(method: str, timeout: float = 60.0, **params: Any) -> Any:
        reply = real(method, timeout, **params)
        if method == "host.probe" and has is not None:
            reply["installs"][0]["mesh_check"] = has
        if method == "job.status":
            reply["reports"] = {steps_of(fake)[-1]["name"]: GOOD_REPORT}
        return reply

    fake.call = call  # type: ignore[method-assign]


def steps_of(fake: FakeRunner) -> list[dict[str, Any]]:
    """The steps of the last job the client sent."""
    return [params for method, params in fake.calls if method == "job.create"][-1]["steps"]


@pytest.mark.parametrize(
    ("has", "choice", "argv", "by"),
    [
        (True, "fast", ["stokesmesh", "check", ".", "--cores", "6"], "stokesmesh"),
        (True, "openfoam", ["checkMesh"], "checkMesh"),
        (False, "fast", ["checkMesh"], "checkMesh"),
        (None, "fast", ["checkMesh"], "checkMesh"),  # an agent from before the check
    ],
)
def test_the_host_and_the_setting_choose_the_check(
    tmp_path: Path, has: Any, choice: str, argv: list[str], by: str
) -> None:
    session, fake = make(tmp_path)
    host_with(fake, has)
    session.execute("mesh.configure", values={"mesh_check": choice, "cores": 6})
    info = session.execute("mesh.generate")
    fake.finish_with()
    settle(session, info["path"])
    assert steps_of(fake)[-1]["argv"] == argv
    assert steps_of(fake)[-1]["parse"] == "checkMesh"
    quality = session.project.find(info["path"]).params["quality"]
    assert quality["checked_by"] == by
    assert quality["mesh_ok"] is True


def test_the_choice_does_not_make_a_mesh_stale(tmp_path: Path) -> None:
    """It says how the mesh is looked at, not what it is."""
    session, fake = make(tmp_path)
    host_with(fake, True)
    info = session.execute("mesh.generate")
    fake.finish_with()
    settle(session, info["path"])
    session.execute("mesh.configure", values={"mesh_check": "openfoam"})
    assert session.project.find(info["path"]).status != "stale"
    assert session.execute("mesh.generate")["reused"] is True


def test_only_the_check_is_replaced_and_keeps_its_time() -> None:
    steps = [
        {"name": "blockMesh", "argv": ["blockMesh"], "timeout_s": 60},
        {"name": "checkMesh", "argv": ["checkMesh"], "timeout_s": 900, "parse": "checkMesh"},
        {"name": "splitMeshRegions", "argv": ["splitMeshRegions", "-cellZones"]},
    ]
    made = with_check(steps, 0)
    assert [made[0], made[2]] == [steps[0], steps[2]]
    assert made[1] == {
        "name": "check",
        "argv": ["stokesmesh", "check", ".", "--cores", "1"],
        "timeout_s": 900,
        "parse": "checkMesh",
    }


def test_the_agent_takes_the_check_on_its_own_case_only() -> None:
    def allowed(text: str) -> bool:
        return any(re.fullmatch(p, text) for p in ARGV_PATTERNS["stokesmesh"])

    assert allowed("check .")
    assert allowed("check . --cores 24")
    assert not allowed("check ../other")
    assert not allowed("check . --cores 24 -o x")
    assert not allowed("check . --cores 1000")


@pytest.mark.parametrize(
    ("page", "has"),
    [
        (b"Looking\n  check       [--cores n]\n  quality\n", True),
        (b"Looking\r\n  check       [--cores n]\r\n", True),
        (b"Looking\n  fit-check   --surface a.stl\n  surface-check a.stl\n", False),
    ],
)
def test_the_program_is_asked_once_whether_it_has_the_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, page: bytes, has: bool
) -> None:
    program = tmp_path / "stokesmesh.exe"
    program.touch()
    asked: list[Any] = []

    def run(argv: list[str], **_kw: Any) -> Any:
        asked.append(argv)
        return subprocess.CompletedProcess(argv, 0, page, b"")

    monkeypatch.setattr(engine_env.subprocess, "run", run)
    env = EngineEnv(
        bashrc="x",
        env={},
        project="OpenFOAM",
        version="14",
        flavour="org",
        seconds=0,
        native_tools={"stokesmesh": str(program)},
    )
    assert engine_env.has_mesh_check(env) is has
    assert engine_env.has_mesh_check(env) is has
    assert asked == [[str(program), "--help"]]


def test_a_host_without_or_with_a_broken_stokesmesh_has_no_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def env(tools: dict[str, str]) -> EngineEnv:
        return EngineEnv(
            bashrc="x",
            env={},
            project="OpenFOAM",
            version="14",
            flavour="org",
            seconds=0,
            native_tools=tools,
        )

    assert engine_env.has_mesh_check(env({"blockMesh": "x"})) is False
    program = tmp_path / "stokesmesh.exe"
    program.touch()

    def run(argv: list[str], **_kw: Any) -> Any:
        raise subprocess.TimeoutExpired(argv, 1)

    monkeypatch.setattr(engine_env.subprocess, "run", run)
    assert engine_env.has_mesh_check(env({"stokesmesh": str(program)})) is False


def test_the_parser_reads_a_real_report_of_each_kind() -> None:
    """Logs of `stokesmesh check` on a sound mesh and on one with bad cells."""
    good = parse_checkmesh((LOGS / "stokesmesh-check.good.log").read_text())
    assert good["mesh_ok"] is True
    assert good["failed_checks"] == 0
    for key in ("cells", "points", "faces", "max_non_ortho", "max_skewness", "min_volume"):
        assert good[key] is not None, key
    bad = parse_checkmesh((LOGS / "stokesmesh-check.bad.log").read_text())
    assert bad["mesh_ok"] is False
    assert bad["failed_checks"] >= 1
