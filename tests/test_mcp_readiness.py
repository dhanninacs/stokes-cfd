"""Agent-first plan A2: `stokes-mcp` starts with nothing set up and its first reply says what this
computer can run and what to install (`setup.readiness`)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from stokes.api import Session
from stokes.api.commands.readiness import INSTALL, summary

ROOT = Path(__file__).resolve().parent.parent


class _NoEngine(Session):
    """A session whose computer has no OpenFOAM: the probe answers as an empty machine does."""

    def execute(self, command: str, /, **params: Any) -> Any:  # Any: JSON
        if command == "host.probe":
            return {
                "available": False,
                "why": "no OpenFOAM install was found",
                "record": {"tools": {}, "installs": [], "gpus": [], "cpu_count": 2},
            }
        return super().execute(command, **params)


def test_a_computer_without_openfoam_is_told_how_to_get_it() -> None:
    answer = _NoEngine().execute("setup.readiness")
    assert answer["ready"] is False
    assert answer["openfoam"]["found"] is False
    assert answer["meshers"] == [] and "snappy" in answer["meshers_missing"]
    missing = {entry["item"]: entry for entry in answer["install"]}
    assert "no OpenFOAM" in missing["openfoam"]["why"]
    assert missing["openfoam"]["how"] in INSTALL["openfoam"].values()
    assert "Not ready" in summary(answer)


@pytest.mark.parametrize("item", sorted(INSTALL))
def test_every_missing_piece_has_a_way_to_get_it_on_every_platform(item: str) -> None:
    ways = INSTALL[item]
    assert "any" in ways or {"win32", "linux", "darwin"} <= set(ways)


def test_readiness_needs_no_project_and_changes_nothing() -> None:
    session = Session()
    answer = session.execute("setup.readiness")
    assert session.project is None and session.journal.records == []
    assert set(answer) >= {"ready", "computer", "openfoam", "meshers", "install", "next"}
    assert answer["projects_folder"]


def test_stokes_mcp_starts_on_an_empty_home_and_its_first_reply_says_what_it_can_run(
    tmp_path: Path,
) -> None:
    home = tmp_path / "home"
    env = {
        **os.environ,
        "STOKES_USER_HOME": str(home),
        "PYTHONPATH": os.pathsep.join([str(ROOT), str(ROOT / "agent")]),
        "PYTHONUTF8": "1",
    }
    hello = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {}},
    }
    done = subprocess.run(
        [sys.executable, "-m", "stokes.mcp"],
        input=json.dumps(hello) + "\n",
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        timeout=180,
        check=False,
    )
    reply = json.loads(next(line for line in done.stdout.splitlines() if line.strip()))
    text = reply["result"]["instructions"]
    assert "This computer:" in text
    assert str(home / "Projects") in text  # projects go under the empty home
    # Ready, or not ready with each missing piece and how to get it. Which pieces are missing
    # depends on the computer (CI has no CAD kernel or implicit mesher, and may or may not have
    # OpenFOAM), so the test asks only for the shape of the answer.
    assert ("Ready to mesh and solve." in text) != ("Not ready to mesh and solve yet." in text)
    if "Not ready" in text:
        assert "\nMissing " in text
