"""The supervised agent and what `agent.info` says about a host (ADR-0062).

**Three things are asserted, each through the entry point a supervisor or a client really uses:**

* `--no-idle-exit` gives an agent that stays in the foreground and has no idle exit, and the
  default (detached, twelve idle hours) is exactly what it was;
* the session record says `supervised` and still carries no secret, and a clean stop removes only
  the agent's own record;
* `agent.info` reports the agent, protocol and Python versions, and - when asked - the solvers,
  answering with nulls rather than an error on a host that has none.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

import stokes_agent
from stokes_agent import daemon, protocol, solvers
from stokes_agent.__main__ import _serve_detached, main
from stokes_agent.client import AgentClient
from stokes_agent.engine_env import EngineEnv, EngineEnvError
from stokes_agent.server import AgentServer

AGENT_SOURCE = Path(__file__).resolve().parent.parent / "agent"


# ------------------------------------------------------------------ the command line


def test_no_idle_exit_and_idle_exit_cannot_be_combined(capsys: pytest.CaptureFixture[str]) -> None:
    """One says "never", the other says "after n seconds"; picking one silently would be a guess."""
    with pytest.raises(SystemExit) as stopped:
        main(["--serve", "--state-dir", "x", "--no-idle-exit", "--idle-exit", "5"])
    assert stopped.value.code == 2
    assert "cannot be given together" in capsys.readouterr().err


def test_no_idle_exit_needs_a_state_directory(capsys: pytest.CaptureFixture[str]) -> None:
    """Without a state directory it would be the local agent, which prints a token to a pipe: a
    supervisor asking for that has left out the half a client finds the agent by."""
    with pytest.raises(SystemExit) as stopped:
        main(["--serve", "--no-idle-exit"])
    assert stopped.value.code == 2
    assert "--state-dir" in capsys.readouterr().err


# ------------------------------------------------------------------ the session record


def test_a_supervised_session_round_trips_and_an_older_record_reads_as_not(tmp_path: Path) -> None:
    session = daemon.Session(pid=4242, port=51000, started=1.5, protocol=3, supervised=True)
    daemon.write_session(tmp_path, session)
    assert daemon.read_session(tmp_path) == session
    # A record written before the key existed, and one whose value is not a boolean.
    older = daemon.Session.from_json({"pid": 1, "port": 2, "started": 3.0, "protocol": 3})
    assert older is not None and older.supervised is False
    odd = daemon.Session.from_json({"pid": 1, "port": 2, "supervised": "yes"})
    assert odd is not None and odd.supervised is False


def test_clear_session_removes_only_the_record_of_that_pid(tmp_path: Path) -> None:
    """An agent stopping must not remove the record of another that has started since."""
    daemon.write_session(tmp_path, daemon.Session(pid=4242, port=51000, started=1.0, protocol=3))
    assert daemon.clear_session(tmp_path, 9999) is False
    assert daemon.read_session(tmp_path) is not None
    assert daemon.clear_session(tmp_path, 4242) is True
    assert daemon.read_session(tmp_path) is None
    assert daemon.clear_session(tmp_path, 4242) is False, "no record is not an error"


# ------------------------------------------------------------------ the serve function


async def _wait_for_session(folder: Path, timeout: float = 20.0) -> daemon.Session:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        found = daemon.read_session(folder)
        if found is not None:
            return found
        await asyncio.sleep(0.02)
    raise AssertionError("the agent never wrote its session record")


def test_a_supervised_agent_does_not_detach_has_no_idle_exit_and_clears_its_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The whole supervised path in one process: started as a supervisor starts it, found by its
    record, authenticated with the secret in its folder, asked what it is, and stopped."""
    detached: list[bool] = []
    monkeypatch.setattr(daemon, "detach", lambda: detached.append(True))
    folder = tmp_path / "agent"

    async def scenario() -> tuple[daemon.Session, dict[str, Any]]:
        serving = asyncio.create_task(_serve_detached(0, str(folder), None, supervised=True))
        session = await _wait_for_session(folder)
        client = await AgentClient.connect_mutual(
            "127.0.0.1", session.port, daemon.read_secret(folder) or "missing"
        )
        try:
            info = await client.call("agent.info")
            # The owner's close over the wire ends the server, as a supervisor's stop would.
            await client.call("agent.shutdown")
        finally:
            await client.close()
        await asyncio.wait_for(serving, timeout=20)
        return session, dict(info)

    session, info = asyncio.run(scenario())
    assert detached == [], "a supervised agent must stay in the foreground"
    assert session.supervised is True
    assert session.pid == os.getpid()
    assert info["supervised"] is True
    assert info["idle_exit"] is None, "a supervised agent has no idle exit"
    assert daemon.read_session(folder) is None, "a clean stop leaves no record behind"
    # The one line it prints says where to look and carries nothing to authenticate with.
    printed = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert set(printed) == {"host", "port", "state_dir"}


def test_the_default_agent_still_detaches_and_exits_when_idle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """**The existing behaviour, pinned beside the new one**: without `--no-idle-exit` the agent
    detaches, exits once idle, and leaves its record as it always has."""
    detached: list[bool] = []
    monkeypatch.setattr(daemon, "detach", lambda: detached.append(True))
    folder = tmp_path / "agent"

    asyncio.run(asyncio.wait_for(_serve_detached(0, str(folder), 1), timeout=30))
    assert detached == [True]
    session = daemon.read_session(folder)
    assert session is not None and session.supervised is False


def test_the_default_idle_exit_is_still_twelve_hours(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What `_serve_detached` hands the server when nothing is said, read off the server itself."""
    seen: list[tuple[int | None, bool]] = []

    class Recording(AgentServer):
        async def serve_forever(self) -> None:
            seen.append((self._idle_exit_s, self.supervised))
            await self.stop()

    monkeypatch.setattr(daemon, "detach", lambda: None)
    monkeypatch.setattr("stokes_agent.server.AgentServer", Recording)
    asyncio.run(_serve_detached(0, str(tmp_path / "a"), None))
    asyncio.run(_serve_detached(0, str(tmp_path / "b"), None, supervised=True))
    assert seen == [(daemon.IDLE_EXIT_S, False), (None, True)]


# ------------------------------------------------------------------ the real command line


def _start_supervised(state: Path) -> subprocess.Popen[str]:
    env = {**os.environ, "PYTHONPATH": str(AGENT_SOURCE), "STOKES_AGENT_STATE_DIR": str(state)}
    command = [sys.executable, "-m", "stokes_agent", "--serve", "--state-dir", str(state)]
    return subprocess.Popen(
        [*command, "--no-idle-exit"],
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def test_the_REAL_CLI_runs_supervised_in_the_foreground(tmp_path: Path) -> None:
    """Through `python -m stokes_agent`, because the idle wiring once existed everywhere but the
    entry point. The process a supervisor started IS the agent (no fork, the recorded pid is the
    child's), a client it never met attaches with the secret from its folder, and on POSIX a
    SIGTERM - a supervisor's stop - ends it cleanly and removes its record."""
    state = tmp_path / "agent"
    process = _start_supervised(state)
    agent_pid = 0
    try:
        session = asyncio.run(_wait_for_session(state, timeout=60))
        agent_pid = session.pid
        if os.name != "nt":
            # A Windows virtual environment's `python.exe` is a launcher with the interpreter as
            # its child, so the two pids differ there for a reason that is not ours.
            assert agent_pid == process.pid, "the supervised agent forked away from its supervisor"
        assert session.supervised is True
        assert session.protocol == protocol.PROTOCOL_VERSION

        async def ask() -> dict[str, Any]:
            client = await AgentClient.connect_mutual(
                "127.0.0.1", session.port, daemon.read_secret(state) or "missing"
            )
            try:
                return dict(await client.call("agent.info"))
            finally:
                await client.close()

        info = asyncio.run(ask())
        assert info["supervised"] is True and info["idle_exit"] is None
        assert process.poll() is None, "the supervised agent exited by itself"
        if os.name != "nt":
            process.send_signal(signal.SIGTERM)
            assert process.wait(timeout=30) == 0, "SIGTERM did not stop it cleanly"
            assert daemon.read_session(state) is None
    finally:
        if process.poll() is None:
            process.kill()
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.communicate(timeout=30)
        if agent_pid and agent_pid != process.pid and daemon.process_alive(agent_pid):
            # The interpreter behind a Windows launcher: stopped by its own pid, never left behind.
            with contextlib.suppress(OSError):
                os.kill(agent_pid, signal.SIGTERM)


# ------------------------------------------------------------------ agent.info


def _info(solvers_flag: bool | None = None) -> dict[str, Any]:
    async def scenario() -> dict[str, Any]:
        server = AgentServer()
        host, port = await server.start()
        client = await AgentClient.connect(host, port, server.token)
        try:
            if solvers_flag is None:
                return dict(await client.call("agent.info"))
            return dict(await client.call("agent.info", solvers=solvers_flag))
        finally:
            await client.close()
            await server.stop()

    return dict(asyncio.run(scenario()))


def test_agent_info_reports_the_versions_without_looking_for_solvers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The plain call is the cheap one a client makes first: it must not source an install."""

    def never() -> dict[str, Any]:
        raise AssertionError("agent.info looked for solvers without being asked")

    monkeypatch.setattr(solvers, "solver_versions", never)
    info = _info()
    assert info["agent"] == f"stokes-agent/{stokes_agent.__version__}"
    assert info["version"] == stokes_agent.__version__
    assert info["protocol"] == protocol.PROTOCOL_VERSION
    assert info["python"].split(".")[:2] == [str(part) for part in sys.version_info[:2]]
    assert info["supervised"] is False and info["idle_exit"] is None
    assert "agent.info" in info["methods"]
    assert "solvers" not in info


def test_agent_info_adds_the_solvers_when_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    answer = {"openfoam": None, "why": "none here", "programs": {}}
    monkeypatch.setattr(solvers, "solver_versions", lambda: answer)
    assert _info(True)["solvers"] == answer
    assert "solvers" not in _info(False)


def test_agent_info_refuses_a_solvers_flag_that_is_not_a_boolean() -> None:
    from stokes_agent.client import AgentError

    async def scenario() -> None:
        server = AgentServer()
        host, port = await server.start()
        client = await AgentClient.connect(host, port, server.token)
        try:
            with pytest.raises(AgentError) as refused:
                await client.call("agent.info", solvers="yes")
            assert refused.value.code == "agent.bad_params"
        finally:
            await client.close()
            await server.stop()

    asyncio.run(scenario())


# ------------------------------------------------------------------ the solvers


def test_a_host_with_no_openfoam_answers_with_nulls(monkeypatch: pytest.MonkeyPatch) -> None:
    def none(bashrc: str | None = None) -> EngineEnv:
        raise EngineEnvError("no supported OpenFOAM install on this host")

    monkeypatch.setattr(solvers, "get_env", none)
    found = solvers.solver_versions()
    assert found["openfoam"] is None
    assert "no supported OpenFOAM" in found["why"]
    assert set(found["programs"]) == set(solvers.PROGRAMS)
    assert all(entry == {"path": None, "version": None} for entry in found["programs"].values())


def test_the_programs_an_install_has_are_reported_with_their_sidecar_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A fake install: one GPU program with a version file, one without, the rest absent."""
    with_version = tmp_path / "gpuSimpleFoam"
    with_version.write_text("")
    (tmp_path / "gpuSimpleFoam.version").write_text("10c9541abc\nsecond line ignored\n")
    without = tmp_path / "gpuPimpleFoam"
    without.write_text("")
    made = EngineEnv(
        bashrc=str(tmp_path / "bashrc"),
        env={"PATH": str(tmp_path)},
        project="OpenFOAM",
        version="14",
        flavour="org",
        seconds=0.0,
        # `native_tools` is how an install names its programs outright, so the test does not
        # depend on the platform's rules for what counts as executable on a PATH.
        native_tools={"gpuSimpleFoam": str(with_version), "gpuPimpleFoam": str(without)},
    )
    monkeypatch.setattr(solvers, "get_env", lambda bashrc=None: made)
    found = solvers.solver_versions()
    assert found["why"] == ""
    assert found["openfoam"]["version"] == "14"
    assert found["openfoam"]["flavour"] == "org"
    assert found["openfoam"]["supported"] is True
    assert found["openfoam"]["install"].startswith("e_")
    assert found["programs"]["gpuSimpleFoam"] == {
        "path": str(with_version),
        "version": "10c9541abc",
    }
    assert found["programs"]["gpuPimpleFoam"] == {"path": str(without), "version": None}
    assert found["programs"]["gpuVoFFoam"] == {"path": None, "version": None}


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (b"v1.2.0-3-g10c9541\n", "v1.2.0-3-g10c9541"),
        (b"  main  \n", "main"),
        (b"", None),
        (b"\n\n", None),
        (b"two words\n", None),
        (b"$(rm -rf x)\n", None),
        (b"\xff\xfe\x00binary", None),
        (b"a" * 500, None),
    ],
)
def test_a_version_file_is_one_line_of_plain_text_or_nothing(
    tmp_path: Path, content: bytes, expected: str | None
) -> None:
    """The file is on the agent's own disk and is still input: its text goes to a client."""
    (tmp_path / "gpuSimpleFoam.version").write_bytes(content)
    assert solvers.read_version(tmp_path / "gpuSimpleFoam") == expected
    # The Windows spelling of the program finds the same file.
    assert solvers.read_version(tmp_path / "gpuSimpleFoam.exe") == expected


def test_no_version_file_is_no_version(tmp_path: Path) -> None:
    assert solvers.read_version(tmp_path / "gpuSimpleFoam") is None
