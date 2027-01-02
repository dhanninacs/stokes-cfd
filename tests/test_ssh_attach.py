"""Attaching to an agent this client did not start (ADR-0062).

**What is asserted is the decision, with ssh replaced by fakes and the handshake left real.** A
host's agent may be a service its owner runs; the client must use it rather than start another,
fall back to launching only when nothing usable is there, and never accept less proof than the
mutual handshake against the host's own secret.

No network: the "host" is a real `AgentServer` on loopback in serve mode, and the functions that
would run `ssh` (`remote_session`, `remote_alive`, `read_secret`, the tunnel, the launch) are
replaced on the module that calls them.
"""

from __future__ import annotations

import asyncio
import os
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from stokes.run import ssh, ssh_runner
from stokes.run.errors import RunnerUnavailable
from stokes.run.ssh_hosts import SshHost
from stokes_agent.client import AgentClient, NoAgentAnswered
from stokes_agent.protocol import PROTOCOL_VERSION
from stokes_agent.server import AgentServer

HOST = SshHost(
    name="gpubox",
    host="gpubox.example",
    user="stokes",
    port=22,
    key="",
    python="python3",
    added="2026-12-20T00:00:00Z",
)
SECRET = "5ec4e7" * 10


def record(pid: int = 4242, port: int = 51000, **more: Any) -> dict[str, Any]:
    return {"pid": pid, "port": port, "started": 1.0, "protocol": PROTOCOL_VERSION, **more}


class Remote:
    """What the host would answer over ssh, and a count of what was asked of it."""

    def __init__(self, session: dict[str, Any] | None = None, alive: bool = True) -> None:
        self.session = session
        self.alive = alive
        self.launched: list[dict[str, Any] | None] = []
        self.fresh: dict[str, Any] = record(pid=7777, port=52000)

    def install(self, monkeypatch: pytest.MonkeyPatch, module: Any) -> None:
        """Replace the ssh-running functions on one module (`ssh` or `ssh_runner`)."""
        if hasattr(module, "remote_session"):
            monkeypatch.setattr(module, "remote_session", lambda host, home=None: self.session)
        if hasattr(module, "remote_alive"):
            monkeypatch.setattr(module, "remote_alive", lambda host, pid, home=None: self.alive)
        if hasattr(module, "launch_agent"):
            monkeypatch.setattr(module, "launch_agent", self.launch)

    def launch(
        self, host: SshHost, home: Path | None = None, *, stale: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        self.launched.append(stale)
        self.session = self.fresh
        return self.fresh


# ------------------------------------------------------------------ the decision in `ssh`


def test_a_running_agent_is_used_whoever_started_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """A supervised agent's record and a detached one's are attached to alike, and nothing is
    launched for either."""
    for session in (record(), record(supervised=True)):
        remote = Remote(session)
        remote.install(monkeypatch, ssh)
        assert ssh.running_agent(HOST) == session
        assert ssh.ensure_agent(HOST) == session
        assert remote.launched == []


def test_no_record_or_a_dead_pid_means_launch(monkeypatch: pytest.MonkeyPatch) -> None:
    """The existing launch path is the fallback, and it is told which record was stale."""
    nothing = Remote(None)
    nothing.install(monkeypatch, ssh)
    assert ssh.running_agent(HOST) is None
    assert ssh.ensure_agent(HOST) == nothing.fresh
    assert nothing.launched == [None]

    stale = record(pid=31337)
    gone = Remote(stale, alive=False)
    gone.install(monkeypatch, ssh)
    assert ssh.running_agent(HOST) is None
    assert ssh.ensure_agent(HOST) == gone.fresh
    assert gone.launched == [stale]


@pytest.mark.parametrize("pid", ["4242", None, True, 0, -1])
def test_a_record_without_a_usable_pid_is_not_an_agent(
    monkeypatch: pytest.MonkeyPatch, pid: Any
) -> None:
    """`session.json` is a file on another machine: a pid that is not a positive integer is never
    put on a command line, and the answer is "none"."""
    asked: list[int] = []

    def alive(host: SshHost, checked: int, home: Path | None = None) -> bool:
        asked.append(checked)
        return checked > 0

    monkeypatch.setattr(ssh, "remote_session", lambda host, home=None: record(pid=pid))
    monkeypatch.setattr(ssh, "remote_alive", alive)
    assert ssh.running_agent(HOST) is None
    assert all(isinstance(value, int) and not isinstance(value, bool) for value in asked)


def test_an_agent_of_another_protocol_is_refused_by_name_and_not_replaced(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """It may be running a job, and a second agent in its state folder would take its record. The
    message says which versions and what to do; nothing is launched."""
    remote = Remote(record(protocol=PROTOCOL_VERSION + 1))
    remote.install(monkeypatch, ssh)
    with pytest.raises(ssh.SshError) as refused:
        ssh.ensure_agent(HOST)
    assert refused.value.code == "host.agent_protocol"
    assert str(PROTOCOL_VERSION + 1) in str(refused.value) and "gpubox" in str(refused.value)
    assert remote.launched == []


def test_starting_an_agent_does_not_return_the_stale_record(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The dead agent's `session.json` is still on the host when the poll begins. Returning it
    would hand the caller a port nothing listens on, so the poll waits for a different record."""
    stale, fresh = record(pid=1, port=1111), record(pid=2, port=2222)
    answers = iter([stale, stale, fresh])
    commands: list[list[str]] = []

    def run_remote(host: SshHost, command: list[str], **more: Any) -> None:
        commands.append(command)

    monkeypatch.setattr(ssh, "run_remote", run_remote)
    monkeypatch.setattr(ssh, "remote_session", lambda host, home=None: next(answers))
    monkeypatch.setattr(ssh.time, "sleep", lambda seconds: None)
    assert ssh.start_agent(HOST, stale=stale) == fresh
    assert len(commands) == 1, "one start command, however long the wait"
    # And the launch command is the existing one: detached, with its own idle exit.
    assert "--no-idle-exit" not in commands[0][-1]


# ------------------------------------------------------------------ the runner, handshake real


class Agent:
    """A serve-mode agent on loopback in its own thread: the "host" of these tests."""

    def __init__(self, secret: str = SECRET, supervised: bool = True) -> None:
        self.secret = secret
        self.supervised = supervised
        self.port = 0
        self._ready = threading.Event()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._server: AgentServer | None = None
        self._thread = threading.Thread(target=lambda: asyncio.run(self._serve()), daemon=True)

    async def _serve(self) -> None:
        self._server = AgentServer(token=self.secret, mode="serve", supervised=self.supervised)
        _host, self.port = await self._server.start()
        self._loop = asyncio.get_running_loop()
        self._ready.set()
        await self._server.serve_forever()

    def __enter__(self) -> Agent:
        self._thread.start()
        assert self._ready.wait(timeout=20), "the test agent did not start"
        return self

    def __exit__(self, *exc: object) -> None:
        if self._loop is not None and self._server is not None:
            self._loop.call_soon_threadsafe(self._server.request_stop)
        self._thread.join(timeout=20)


class FakeTunnel:
    """A tunnel that forwards nothing: the "remote" port is already a loopback port here."""

    opened: list[FakeTunnel] = []

    def __init__(self, host: SshHost, remote_port: int, home: Path | None = None) -> None:
        self.local_port = remote_port
        self.closed = False
        FakeTunnel.opened.append(self)

    def open(self, timeout: float = 30.0) -> int:
        return self.local_port

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def wired(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The runner with its tunnel replaced; each test supplies the remote's answers."""
    FakeTunnel.opened = []
    monkeypatch.setattr(ssh_runner, "Tunnel", FakeTunnel)
    yield
    FakeTunnel.opened = []


def test_the_runner_attaches_to_a_supervised_agent_it_did_not_start(
    monkeypatch: pytest.MonkeyPatch, wired: None
) -> None:
    """End to end over loopback: the agent was started by "someone else", the runner finds its
    record, proves itself with the host's secret, and talks to it. Nothing is launched."""
    with Agent() as agent:
        remote = Remote(record(pid=os.getpid(), port=agent.port, supervised=True))
        remote.install(monkeypatch, ssh)
        remote.install(monkeypatch, ssh_runner)
        monkeypatch.setattr(ssh_runner, "read_secret", lambda host, home=None: SECRET)
        runner = ssh_runner.SshRunner(HOST)
        try:
            info = runner.call("agent.info", timeout=20.0)
            assert info["supervised"] is True
            assert info["protocol"] == PROTOCOL_VERSION
            assert runner.attached is True
            assert remote.launched == []
        finally:
            runner.close()
    assert all(tunnel.closed for tunnel in FakeTunnel.opened)


def test_attaching_needs_the_hosts_secret_and_a_refusal_launches_nothing(
    monkeypatch: pytest.MonkeyPatch, wired: None
) -> None:
    """**The security model is the handshake, unchanged.** A client that does not hold the secret
    the agent holds is refused, the host is reported unusable, and the refusal is NOT treated as
    "no agent": starting a second agent beside one that refused us would hide the refusal."""
    with Agent() as agent:
        remote = Remote(record(pid=os.getpid(), port=agent.port, supervised=True))
        remote.install(monkeypatch, ssh)
        remote.install(monkeypatch, ssh_runner)
        monkeypatch.setattr(ssh_runner, "read_secret", lambda host, home=None: "not-the-secret")
        runner = ssh_runner.SshRunner(HOST)
        with pytest.raises(RunnerUnavailable):
            runner.call("agent.info", timeout=20.0)
        assert runner.available is False
        assert "handshake rejected" in runner.why
        assert remote.launched == []
        assert runner.attached is None
    assert FakeTunnel.opened and all(tunnel.closed for tunnel in FakeTunnel.opened)


def test_a_supervised_agent_refuses_the_bare_token_hello() -> None:
    """Supervised is still serve mode: knowing a token is not enough, the mutual handshake is the
    only way in (the downgrade rule of `stokes_agent.handshake`)."""
    from stokes.errors import ProtocolError

    async def scenario(port: int) -> None:
        with pytest.raises(ProtocolError):
            await AgentClient.connect("127.0.0.1", port, SECRET)

    with Agent() as agent:
        asyncio.run(scenario(agent.port))


def test_with_no_agent_running_the_runner_launches_one(
    monkeypatch: pytest.MonkeyPatch, wired: None
) -> None:
    """The fallback: no record on the host, so the existing launch path runs, and the runner says
    it did not attach."""
    with Agent(supervised=False) as agent:
        remote = Remote(None)
        remote.fresh = record(pid=os.getpid(), port=agent.port)
        remote.install(monkeypatch, ssh)
        remote.install(monkeypatch, ssh_runner)
        monkeypatch.setattr(ssh_runner, "read_secret", lambda host, home=None: SECRET)
        runner = ssh_runner.SshRunner(HOST)
        try:
            assert runner.call("ping", timeout=20.0) == {"pong": True}
            assert runner.attached is False
            assert remote.launched == [None]
        finally:
            runner.close()


def test_a_recorded_port_that_is_not_an_agent_falls_back_to_launch(
    monkeypatch: pytest.MonkeyPatch, wired: None
) -> None:
    """After a reboot the recorded pid can belong to another program, and the recorded port to
    nothing. That is "no agent", not a refusal: the runner launches one and uses it."""
    silent = _silent_listener()
    try:
        with Agent(supervised=False) as agent:
            stale = record(pid=os.getpid(), port=silent.getsockname()[1])
            remote = Remote(stale)
            remote.fresh = record(pid=os.getpid(), port=agent.port)
            remote.install(monkeypatch, ssh)
            remote.install(monkeypatch, ssh_runner)
            monkeypatch.setattr(ssh_runner, "read_secret", lambda host, home=None: SECRET)
            runner = ssh_runner.SshRunner(HOST)
            try:
                assert runner.call("ping", timeout=20.0) == {"pong": True}
                assert runner.attached is False
                assert remote.launched == [stale], "the launch must know which record was stale"
            finally:
                runner.close()
    finally:
        silent.close()
    assert FakeTunnel.opened[0].closed, "the tunnel to the wrong port was left open"


def _silent_listener() -> Any:
    """A loopback port that accepts a connection and closes it without a word: another program."""
    import socket

    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(4)

    def serve() -> None:
        while True:
            try:
                connection, _address = listener.accept()
            except OSError:
                return
            connection.close()

    threading.Thread(target=serve, daemon=True).start()
    return listener


def test_a_peer_that_does_not_speak_the_protocol_is_no_agent_answered() -> None:
    """The client tells "nothing here is an agent" from "an agent refused us" by type, not by
    reading a message."""
    silent = _silent_listener()

    async def scenario() -> None:
        with pytest.raises(NoAgentAnswered):
            await AgentClient.connect_mutual("127.0.0.1", silent.getsockname()[1], SECRET)

    try:
        asyncio.run(scenario())
    finally:
        silent.close()


def test_a_remote_command_never_inherits_stdin(monkeypatch: pytest.MonkeyPatch) -> None:
    """ADR-0062, the SSH run: an inherited stdin made Windows' ssh sit out the whole timeout once a
    tunnel was open, so every attach after the first in a process failed."""
    import subprocess

    seen: dict[str, Any] = {}

    def fake_run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        seen.update(kwargs)
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(ssh.subprocess, "run", fake_run)
    ssh.run_remote(HOST, ["true"])
    assert seen.get("stdin") is subprocess.DEVNULL
