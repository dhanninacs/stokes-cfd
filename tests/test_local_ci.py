"""tools/local_ci.py: the same commands as the workflow, and an honest verdict."""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from tools import local_ci

WORKFLOW = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "ci.yml"
#: Workflow lines the script does another way, so as not to change the computer it runs on.
DONE_IN_PYTHON = {
    f"rustup default {local_ci.RUST}": "RUSTUP_TOOLCHAIN in job_environment",
    "mkdir -p bin": "place_mesher",
    "cp target/release/stokes-implicit-mesh bin/": "place_mesher",
}


def _workflow_commands() -> list[str]:
    """Every command of every ``run:`` in the workflow, read by indentation (no YAML parser is a
    dependency)."""
    found: list[str] = []
    block: int | None = None
    for line in WORKFLOW.read_text(encoding="utf-8").splitlines():
        indent = len(line) - len(line.lstrip())
        if block is not None and line.strip() and indent <= block:
            block = None
        if block is not None:
            if line.strip():
                found.append(line.strip())
        elif match := re.match(r"\s*(?:- )?run: (.*)", line):
            if match[1].strip() == "|":
                block = indent
            else:
                found.append(match[1].strip())
    # The mesher's path is set in the environment by place_mesher.
    return [re.sub(r"^STOKES_IMPLICIT_MESHER=\S+ ", "", command) for command in found]


def _local_commands() -> set[str]:
    return {c for job in local_ci.JOBS.values() for step in job.steps for c in step.commands}


def test_the_script_and_the_workflow_run_the_same_commands() -> None:
    workflow = set(_workflow_commands())
    assert len(workflow) > 15, "the workflow was not read"
    assert set(DONE_IN_PYTHON) <= workflow
    assert workflow - set(DONE_IN_PYTHON) == _local_commands()


def test_the_versions_are_the_workflows() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    listed = re.search(r"python: \[(.*)\]", text)
    assert listed is not None
    gates = {j.python for j in local_ci.JOBS.values() if j.steps is local_ci.GATES}
    assert set(re.findall(r'"([\d.]+)"', listed[1])) == gates
    assert f'node-version: "{local_ci.NODE_MAJOR}"' in text


def test_a_job_that_could_not_run_is_not_a_pass() -> None:
    passed = local_ci.Outcome("a")
    absent = local_ci.Outcome("b", local_ci.NOT_RUN)
    failed = local_ci.Outcome("c", local_ci.FAIL)
    assert local_ci.verdict([passed]) == 0
    assert local_ci.verdict([passed, absent]) == 2
    assert local_ci.verdict([passed, absent, failed]) == 1


def test_a_missing_python_is_reported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(local_ci, "venv_command", lambda version, target: None)
    outcome = local_ci.run_job(local_ci.JOBS["py3.14"], "HEAD", tmp_path, lambda line: None)
    assert outcome.state == local_ci.NOT_RUN and "Python 3.14" in outcome.lines[0]


def test_the_environment_leaves_out_what_ci_does_not_have(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STOKES_FOAMWIN_ENV", "x")
    monkeypatch.setenv("PYTHONPATH", "x")
    env = local_ci.job_environment(tmp_path)
    assert "STOKES_FOAMWIN_ENV" not in env and "PYTHONPATH" not in env
    assert env["PATH"].startswith(str(tmp_path / "venv"))


def test_a_command_reports_its_exit_and_a_missing_program(tmp_path: Path) -> None:
    env = local_ci.job_environment(tmp_path)
    log = tmp_path / "log"
    assert local_ci.run_command([sys.executable, "-c", "print('hello')"], tmp_path, env, log)
    assert not local_ci.run_command(
        [sys.executable, "-c", "raise SystemExit(3)"], tmp_path, env, log
    )
    assert not local_ci.run_command(["no-such-program-here"], tmp_path, env, log)
    text = log.read_text(encoding="utf-8")
    assert "hello" in text and "no-such-program-here is not installed" in text


def test_the_run_folder_has_its_full_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    if sys.platform != "win32":
        pytest.skip("short names are Windows' own")
    import ctypes

    folder = tmp_path / "a folder with a long name"
    folder.mkdir()
    buffer = ctypes.create_unicode_buffer(1024)
    ctypes.windll.kernel32.GetShortPathNameW(str(folder), buffer, len(buffer))
    if "~" not in Path(buffer.value).name:
        pytest.skip("this drive keeps no short names")
    monkeypatch.setattr(tempfile, "tempdir", buffer.value)
    assert local_ci.work_folder().parent == folder.resolve()


def test_a_new_environment_gets_a_current_pip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ran: list[list[str]] = []

    def record(argv: list[str], *_: object) -> bool:
        ran.append(argv)
        return True

    monkeypatch.setattr(local_ci, "run_command", record)
    monkeypatch.setattr(local_ci, "venv_command", lambda version, target: ["make-venv"])
    local_ci.run_job(local_ci.JOBS["py3.13"], "HEAD", tmp_path, lambda line: None)
    assert ran[ran.index(["make-venv"]) + 1] == local_ci.UPDATE_PIP


def test_removing_a_run_takes_read_only_files_too(tmp_path: Path) -> None:
    held = tmp_path / "run" / "object"
    held.parent.mkdir()
    held.write_text("x", encoding="utf-8")
    held.chmod(0o444)
    local_ci.remove_tree(tmp_path / "run")
    assert not (tmp_path / "run").exists()


def _git(folder: Path, *args: str) -> str:
    who = ("-c", "user.name=t", "-c", "user.email=t@example.invalid")
    return subprocess.run(
        ["git", "-C", str(folder), *who, *args], capture_output=True, text=True, check=True
    ).stdout.strip()


def test_a_commit_known_only_by_its_remote_branch_is_checked_out(tmp_path: Path) -> None:
    """From a shallow clone, as `--commit origin/some-branch` in a fresh checkout."""
    source, shallow, target = tmp_path / "source", tmp_path / "shallow", tmp_path / "target"
    source.mkdir()
    _git(source, "init", "--quiet", "-b", "base")
    for branch in ("base", "other"):
        if branch != "base":
            _git(source, "checkout", "--quiet", "-b", branch)
        (source / "name.txt").write_text(branch, encoding="utf-8")
        _git(source, "add", "name.txt")
        _git(source, "commit", "--quiet", "-m", branch)
    _git(
        tmp_path,
        *("clone", "--quiet", "--depth=1", "--no-single-branch", "-b", "base"),
        *(source.as_uri(), str(shallow)),
    )
    commit = _git(shallow, "rev-parse", "origin/other")
    env = local_ci.job_environment(tmp_path)
    for argv in local_ci.checkout_commands(shallow, commit, target):
        assert local_ci.run_command(argv, tmp_path, env, tmp_path / "log"), argv
    assert (target / "name.txt").read_text(encoding="utf-8") == "other"
