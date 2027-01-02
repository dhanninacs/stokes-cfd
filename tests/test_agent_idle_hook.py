"""The owner's idle hook (ADR-0062, M7): off unless the agent was started with one, run once per
idle period, and never anything but the program the owner named.

The clock is the server's injectable one and the program is a recorder, so nothing waits minutes
and nothing is powered off.
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from typing import Any

import pytest

from stokes_agent import watchdog
from stokes_agent.__main__ import main
from stokes_agent.client import AgentClient
from stokes_agent.server import AgentServer


class Recorder:
    def __init__(self) -> None:
        self.runs: list[tuple[str, float]] = []

    def __call__(self, program: str, idle_seconds: float) -> int:
        self.runs.append((program, idle_seconds))
        return 0


async def serve(server: AgentServer, seconds: float) -> None:
    await server.start()
    task = asyncio.create_task(server.serve_forever())
    await asyncio.sleep(seconds)
    server.request_stop()
    await task


def test_no_hook_is_the_default_and_nothing_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    ran = Recorder()
    monkeypatch.setattr(watchdog, "run_hook", ran)
    server = AgentServer()
    asyncio.run(serve(server, 0.6))
    assert ran.runs == [] and server._hook_task is None and server.idle_hook_runs == 0


def test_the_hook_runs_once_after_the_idle_time_and_not_again_while_still_idle(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ran = Recorder()
    monkeypatch.setattr(watchdog, "run_hook", ran)
    server = AgentServer(mode="serve", token="t", idle_hook="/owner/poweroff", idle_hook_s=1)
    asyncio.run(serve(server, 3.0))
    assert len(ran.runs) == 1, "once per idle period, not once per poll"
    assert ran.runs[0][0] == "/owner/poweroff" and ran.runs[0][1] >= 1.0


def test_a_request_is_activity_and_re_arms_the_hook(monkeypatch: pytest.MonkeyPatch) -> None:
    """Asking the agent anything keeps a cloud machine awake; being connected and silent does
    not. After the hook has run, activity lets it run again later."""
    ran = Recorder()
    monkeypatch.setattr(watchdog, "run_hook", ran)

    async def scenario() -> tuple[int, int, int]:
        server = AgentServer(idle_hook="/owner/notify", idle_hook_s=1)
        host, port = await server.start()
        task = asyncio.create_task(server.serve_forever())
        client = await AgentClient.connect(host, port, server.token)
        for _ in range(8):  # two seconds of a client that keeps asking
            await client.call("ping")
            await asyncio.sleep(0.25)
        while_busy = len(ran.runs)
        await asyncio.sleep(2.0)  # connected, silent
        after_quiet = len(ran.runs)
        await client.call("ping")
        await asyncio.sleep(2.0)
        after_more = len(ran.runs)
        await client.close()
        server.request_stop()
        await task
        return while_busy, after_quiet, after_more

    while_busy, after_quiet, after_more = asyncio.run(scenario())
    assert while_busy == 0, "the hook ran while a client was asking"
    assert after_quiet == 1, "a silent connection kept the host awake"
    assert after_more == 2, "activity did not re-arm the hook"


def test_a_running_job_is_not_idle(monkeypatch: pytest.MonkeyPatch) -> None:
    ran = Recorder()
    monkeypatch.setattr(watchdog, "run_hook", ran)
    server = AgentServer(idle_hook="/owner/poweroff", idle_hook_s=1)
    monkeypatch.setattr(server, "_jobs_running", lambda: True)
    asyncio.run(serve(server, 2.5))
    assert ran.runs == []


def test_nothing_on_the_wire_sets_or_changes_the_hook() -> None:
    """The hook is an argument of the agent's own command line. No method takes one, and
    `agent.info` says only how long the wait is."""

    async def scenario() -> dict[str, Any]:
        server = AgentServer(idle_hook="/owner/poweroff", idle_hook_s=1800)
        host, port = await server.start()
        client = await AgentClient.connect(host, port, server.token)
        try:
            info = await client.call("agent.info")
            assert not [name for name in info["methods"] if "hook" in name or "watchdog" in name]
            return dict(info)
        finally:
            await client.close()
            await server.stop()

    info = asyncio.run(scenario())
    assert info["idle_hook"] == 1800
    assert "/owner/poweroff" not in str(info), "the owner's command is not a client's business"


# ------------------------------------------------------------------ the program and the options


def executable(tmp_path: Path) -> Path:
    """A real program this account may run: the interpreter itself, linked or copied in."""
    target = tmp_path / ("hook.exe" if os.name == "nt" else "hook")
    target.write_bytes(Path(sys.executable).read_bytes() if os.name == "nt" else b"#!/bin/sh\n")
    target.chmod(0o755)
    return target


def test_the_hook_must_be_an_absolute_path_to_a_program(tmp_path: Path) -> None:
    program = executable(tmp_path)
    if os.name != "nt":
        tmp_path.chmod(0o755)
    assert watchdog.check_hook(str(program)) == str(program)
    for bad in ("poweroff", "bin/hook", str(tmp_path), str(tmp_path / "absent")):
        with pytest.raises(ValueError):
            watchdog.check_hook(bad)


@pytest.mark.skipif(os.name == "nt", reason="needs POSIX file modes")
def test_a_hook_that_others_can_replace_is_refused_owner_only(tmp_path: Path) -> None:
    program = executable(tmp_path)
    tmp_path.chmod(0o755)
    program.chmod(0o777)
    with pytest.raises(ValueError, match="writable by users other than its owner"):
        watchdog.check_hook(str(program))
    program.chmod(0o755)
    tmp_path.chmod(0o777)
    with pytest.raises(ValueError, match="writable by users other than its owner"):
        watchdog.check_hook(str(program))


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["--serve", "--idle-hook", "/x/hook"], "--state-dir"),
        (["--serve", "--state-dir", "s", "--idle-hook-after", "5"], "needs --idle-hook"),
        (["--serve", "--state-dir", "s", "--idle-hook", "relative/hook"], "absolute path"),
    ],
)
def test_the_options_are_refused_when_they_make_no_sense(
    arguments: list[str], message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as stopped:
        main(arguments)
    assert stopped.value.code == 2
    assert message in capsys.readouterr().err


def test_the_wait_is_bounded(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    program = executable(tmp_path)
    if os.name != "nt":
        tmp_path.chmod(0o755)
    with pytest.raises(SystemExit):
        main(["--serve", "--state-dir", "s", "--idle-hook", str(program), "--idle-hook-after", "0"])
    assert "from 1 to" in capsys.readouterr().err
    assert watchdog.check_minutes(30) == 30


def test_the_program_is_run_alone_with_a_short_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What is run is the one program, with no arguments, no shell and nothing of a client's."""
    seen: dict[str, Any] = {}

    class Done:
        returncode = 0

    def run(argv: list[str], **options: Any) -> Done:
        seen.update(argv=argv, **options)
        return Done()

    monkeypatch.setattr(watchdog.subprocess, "run", run)
    monkeypatch.setenv("STOKES_AGENT_TOKEN", "must-not-be-passed-on")
    assert watchdog.run_hook("/owner/poweroff", 1834.7) == 0
    assert seen["argv"] == ["/owner/poweroff"]
    assert seen.get("shell") is None
    assert seen["env"]["STOKES_IDLE_SECONDS"] == "1834"
    assert "STOKES_AGENT_TOKEN" not in seen["env"]
    assert seen["timeout"] == watchdog.HOOK_TIMEOUT_S


def test_a_program_that_cannot_be_run_is_logged_not_fatal(tmp_path: Path) -> None:
    assert watchdog.run_hook(str(tmp_path / "absent"), 60.0) is None
