"""`host.check`: one walk through the host contract, with what is missing (ADR-0062, M2).

**ssh is replaced by fakes; the decisions are real.** Each test sets what the "host" would answer
(its key, the login, its session record, its agent) and reads the reply an assistant would get.
What is pinned: the reply always lists every step, the walk stops where going on would mislead,
an untrusted host is reported with its fingerprint and **never trusted**, and `attached` says
whether the agent was already there.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from stokes.api import Session
from stokes.errors import StokesError
from stokes.run import host_check, ssh
from stokes.run.hosts import HostRegistry
from stokes.run.ssh_hosts import known_hosts_path
from stokes_agent.protocol import PROTOCOL_VERSION

KEY_LINE = "gpubox.example ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI" + "Fake" * 11
FINGERPRINT = "SHA256:ZmFrZS1maW5nZXJwcmludC1mb3ItdGVzdHM"
OTHER_LINE = KEY_LINE.replace("Fake", "Evil")

SOLVERS: dict[str, Any] = {
    "openfoam": {
        "install": "e_0123456789ab",
        "project": "OpenFOAM",
        "version": "14",
        "flavour": "org",
        "supported": True,
    },
    "why": "",
    "programs": {
        "gpuSimpleFoam": {"path": "/opt/solvers/bin/gpuSimpleFoam", "version": "10c9541"},
        "gpuPimpleFoam": {"path": "/opt/solvers/bin/gpuPimpleFoam", "version": None},
        "gpuFluidFoam": {"path": None, "version": None},
        "gpuVoFFoam": {"path": None, "version": None},
        "coupledSimpleFoam": {"path": "/opt/solvers/bin/coupledSimpleFoam", "version": None},
        "coupledSimpleFoamAmgX": {"path": None, "version": None},
    },
}
GPUS = [
    {
        "name": "NVIDIA A100-SXM4-40GB",
        "memory_bytes": 40 * 1024**3,
        "compute_capability": "8.0",
        "driver": "550.54",
    }
]
INSTALLS = [
    {"id": "e_0123456789ab", "bashrc": "/opt/openfoam14/etc/bashrc", "supported": True, "why": ""}
]


class Host:
    """What the machine answers, and what was asked of it."""

    def __init__(self) -> None:
        self.key_line: str | None = KEY_LINE
        self.login_error: ssh.SshError | None = None
        self.session: dict[str, Any] | None = {
            "pid": 4242,
            "port": 51000,
            "started": 1.0,
            "protocol": PROTOCOL_VERSION,
            "supervised": True,
        }
        self.alive = True
        self.importable = True
        self.commands: list[list[str]] = []
        self.trust_calls = 0

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(host_check.shutil, "which", lambda tool: f"/usr/bin/{tool}")
        monkeypatch.setattr(ssh, "scan_host_key", self.scan)
        monkeypatch.setattr(ssh, "run_remote", self.run_remote)
        monkeypatch.setattr(ssh, "remote_session", lambda host, home=None: self.session)
        monkeypatch.setattr(ssh, "remote_alive", lambda host, pid, home=None: self.alive)
        monkeypatch.setattr(ssh, "check_agent_importable", self.check_importable)
        monkeypatch.setattr(ssh, "trust_host", self.trust)

    def scan(self, host: Any) -> tuple[str, str]:
        if self.key_line is None:
            raise ssh.SshError("cannot reach gpubox to read its host key", code="host.unreachable")
        return self.key_line, FINGERPRINT

    def run_remote(self, host: Any, command: list[str], **more: Any) -> None:
        self.commands.append(command)
        if self.login_error is not None:
            raise self.login_error

    def check_importable(self, host: Any, home: Path | None = None) -> None:
        if not self.importable:
            raise ssh.SshError(
                "python3 on gpubox cannot import stokes_agent", code="host.agent_not_installed"
            )

    def trust(self, *args: Any, **more: Any) -> dict[str, Any]:
        self.trust_calls += 1
        raise AssertionError("host.check must never trust a host")


class Runner:
    """The host's runner: an agent that answers `agent.info` and `host.probe`."""

    name = "gpubox"
    why = ""

    def __init__(self, *, attached: bool | None = True, solvers: Any = SOLVERS) -> None:
        self.available = True
        self.attached = attached
        self.solvers = solvers
        self.gpus: Any = GPUS
        self.old_agent = False
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.closed = False

    def call(self, method: str, timeout: float = 60.0, **params: Any) -> Any:
        self.calls.append((method, params))
        if method == "agent.info":
            if self.old_agent and params:
                from stokes_agent.client import AgentError

                raise AgentError("bad parameters: unexpected keyword argument 'solvers'")
            info: dict[str, Any] = {
                "agent": "stokes-agent/0.0.1.dev0",
                "protocol": PROTOCOL_VERSION,
                "methods": ["agent.info"],
            }
            if not self.old_agent:
                info.update(version="0.0.1.dev0", python="3.13.2", supervised=True, idle_exit=None)
            if params.get("solvers"):
                info["solvers"] = self.solvers
            return info
        if method == "host.probe":
            record: dict[str, Any] = {"installs": INSTALLS, "default_install_id": "e_0123456789ab"}
            if self.gpus is not None:
                record["gpus"] = self.gpus
            return record
        raise AssertionError(f"unexpected call {method}")

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Session:
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setattr("stokes.run.hosts.wsl_host_names", lambda: [])
    made = Session()
    made.execute("host.add", name="gpubox", host="gpubox.example", user="stokes")
    return made


def trust_on_file(line: str = KEY_LINE) -> None:
    """Write our own known_hosts as `host.trust` would have, after a person confirmed the key."""
    target = known_hosts_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(line + "\n", encoding="utf-8")


def wire(session: Session, runner: Runner) -> Runner:
    HostRegistry.of(session)._runners["gpubox"] = runner  # type: ignore[assignment]
    return runner


def statuses(reply: dict[str, Any]) -> dict[str, str]:
    return {entry["id"]: entry["status"] for entry in reply["checks"]}


# ------------------------------------------------------------------ a host that is ready


def test_a_ready_gpu_host_says_so_and_what_it_has(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = Host()
    host.install(monkeypatch)
    trust_on_file()
    runner = wire(session, Runner(attached=True))

    reply = session.execute("host.check", host="gpubox")

    assert reply["ready"] is True and reply["gpu_ready"] is True
    assert reply["kind"] == "ssh" and reply["trusted"] is True
    assert reply["fingerprint"] == FINGERPRINT and reply["confirm"] == ""
    assert reply["attached"] is True, "the agent was already running: the reply must say so"
    assert reply["agent"] == {
        "running": True,
        "pid": 4242,
        "supervised": True,
        "protocol": PROTOCOL_VERSION,
        "agent": "stokes-agent/0.0.1.dev0",
        "version": "0.0.1.dev0",
        "python": "3.13.2",
        "idle_exit": None,
    }
    assert reply["solvers"] == SOLVERS
    assert reply["engines"] == ["coupled.gpu", "coupled.simple", "gpu.pimple", "gpu.simple"]
    assert reply["gpus"] == GPUS
    assert [entry["id"] for entry in reply["checks"]] == list(host_check.STEPS)
    assert set(statuses(reply).values()) <= {"ok", "info"}
    assert reply["missing"] == []
    assert ("agent.info", {"solvers": True}) in runner.calls
    assert host.commands == [["true"]], "the login check runs one harmless command"


def test_the_check_is_remembered_for_the_estimate_without_identifying_more_than_needed(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    Host().install(monkeypatch)
    trust_on_file()
    wire(session, Runner())
    registry = HostRegistry.of(session)
    assert registry.checked("gpubox") is None
    session.execute("host.check", host="gpubox")
    found = registry.checked("gpubox")
    assert found is not None
    assert found["ready"] is True and found["gpu_ready"] is True
    assert found["engines"] == ["coupled.gpu", "coupled.simple", "gpu.pimple", "gpu.simple"]
    assert set(found) == {"ready", "gpu_ready", "engines", "gpus"}
    assert "fingerprint" not in str(found) and "driver" not in str(found)


# ------------------------------------------------------------------ the host key


def test_an_untrusted_host_is_reported_with_its_fingerprint_and_NEVER_trusted(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The point of the command for an assistant: it learns the fingerprint and that a PERSON
    must confirm it. Nothing is written to known_hosts, nothing is sent to the host, and the
    agent is not contacted."""
    host = Host()
    host.install(monkeypatch)
    runner = wire(session, Runner())

    reply = session.execute("host.check", host="gpubox")

    assert reply["ready"] is False and reply["trusted"] is False
    assert reply["fingerprint"] == FINGERPRINT
    assert "host.trust" in reply["confirm"] and "person" in reply["confirm"]
    found = statuses(reply)
    assert found["host_key"] == "action"
    assert found["login"] == found["agent"] == found["agent_info"] == found["gpu"] == "skipped"
    assert [entry["id"] for entry in reply["missing"]] == ["host_key"]
    assert reply["missing"][0]["fix"] == host_check.CONFIRM_HINT
    assert not known_hosts_path().exists(), "host.check wrote a known_hosts"
    assert host.trust_calls == 0
    assert host.commands == [] and runner.calls == [], "an untrusted host was sent something"
    assert [entry["id"] for entry in reply["checks"]] == list(host_check.STEPS)


def test_a_changed_host_key_stops_the_check_and_says_interception(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = Host()
    host.key_line = OTHER_LINE
    host.install(monkeypatch)
    trust_on_file(KEY_LINE)
    runner = wire(session, Runner())

    reply = session.execute("host.check", host="gpubox")

    assert reply["ready"] is False and reply["trusted"] is False
    entry = next(item for item in reply["checks"] if item["id"] == "host_key")
    assert entry["status"] == "missing" and "interception" in entry["detail"]
    assert "replace=true" in entry["fix"]
    assert host.commands == [] and runner.calls == []
    assert known_hosts_path().read_text(encoding="utf-8") == KEY_LINE + "\n", "the file changed"


def test_an_unreachable_host_stops_at_the_first_step_that_needs_it(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = Host()
    host.key_line = None
    host.install(monkeypatch)
    reply = session.execute("host.check", host="gpubox")
    found = statuses(reply)
    assert found["ssh_client"] == "ok" and found["reachable"] == "missing"
    assert found["host_key"] == "skipped" and reply["fingerprint"] == ""
    assert reply["trusted"] is None, "an unreachable host is neither trusted nor untrusted"


# ------------------------------------------------------------------ login and agent


def test_a_refused_login_names_the_fix(session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    host = Host()
    host.login_error = ssh.SshError("ssh to gpubox was refused", code="host.auth_failed")
    host.install(monkeypatch)
    trust_on_file()
    reply = session.execute("host.check", host="gpubox")
    entry = next(item for item in reply["checks"] if item["id"] == "login")
    assert entry["status"] == "missing"
    assert "authorized_keys" in entry["fix"] and "host.keygen" in entry["fix"]
    assert statuses(reply)["agent"] == "skipped"


def test_a_missing_identity_file_is_found_before_a_login_is_tried(
    session: Session, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    session.execute("host.remove", host="gpubox")
    absent = (tmp_path / "nokey").as_posix()
    session.execute("host.add", name="gpubox", host="gpubox.example", user="stokes", key=absent)
    host = Host()
    host.install(monkeypatch)
    trust_on_file()
    reply = session.execute("host.check", host="gpubox")
    found = statuses(reply)
    assert found["identity"] == "missing" and found["login"] == "skipped"
    assert host.commands == []


def test_no_agent_and_no_package_cannot_be_started_and_says_how_to_install(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = Host()
    host.session = None
    host.importable = False
    host.install(monkeypatch)
    trust_on_file()
    runner = wire(session, Runner())
    reply = session.execute("host.check", host="gpubox")
    found = statuses(reply)
    assert found["agent"] == "info" and found["agent_package"] == "missing"
    assert found["agent_info"] == "skipped" and runner.calls == []
    assert reply["agent"] == {"running": False}
    assert "wheel" in next(m["fix"] for m in reply["missing"] if m["id"] == "agent_package")


def test_a_running_agent_is_enough_even_when_the_login_python_cannot_import_it(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A supervised agent may live in an environment the login shell's `python3` is not: the host
    is ready, and the package is a note, not something missing."""
    host = Host()
    host.importable = False
    host.install(monkeypatch)
    trust_on_file()
    wire(session, Runner())
    reply = session.execute("host.check", host="gpubox")
    assert reply["ready"] is True
    assert statuses(reply)["agent_package"] == "info"
    assert "agent_package" not in [entry["id"] for entry in reply["missing"]]


def test_no_agent_running_is_started_on_connect_and_reported_as_not_attached(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = Host()
    host.session = None
    host.install(monkeypatch)
    trust_on_file()
    wire(session, Runner(attached=False))
    reply = session.execute("host.check", host="gpubox")
    assert reply["ready"] is True and reply["attached"] is False
    assert statuses(reply)["agent"] == "info"
    assert reply["agent"]["running"] is True, "it answered, so it is running now"


def test_connect_false_stops_before_anything_that_would_start_an_agent(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = Host()
    host.session = None
    host.install(monkeypatch)
    trust_on_file()
    runner = wire(session, Runner())
    reply = session.execute("host.check", host="gpubox", connect=False)
    assert runner.calls == []
    found = statuses(reply)
    assert found["agent_package"] == "ok" and found["agent_info"] == "skipped"
    assert reply["ready"] is False and reply["attached"] is None


def test_an_agent_of_another_protocol_is_missing_and_nothing_is_contacted(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = Host()
    assert host.session is not None
    host.session["protocol"] = PROTOCOL_VERSION + 1
    host.install(monkeypatch)
    trust_on_file()
    runner = wire(session, Runner())
    reply = session.execute("host.check", host="gpubox")
    entry = next(item for item in reply["checks"] if item["id"] == "agent")
    assert entry["status"] == "missing" and "protocol" in entry["detail"]
    assert runner.calls == []


def test_an_agent_older_than_the_solver_report_is_asked_the_old_way(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    Host().install(monkeypatch)
    trust_on_file()
    runner = wire(session, Runner())
    runner.old_agent = True
    reply = session.execute("host.check", host="gpubox")
    found = statuses(reply)
    assert found["agent_info"] == "action"
    assert found["openfoam"] == "skipped" and found["gpu_programs"] == "skipped"
    assert reply["ready"] is False, "without the solver report OpenFOAM is not known to be there"
    assert [method for method, _ in runner.calls][:2] == ["agent.info", "agent.info"]


def test_a_failed_runner_is_tried_again_rather_than_reporting_the_old_failure(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After the user fixes the cause (trusts the key), the next check must see the host as it
    is now: an `SshRunner` keeps its failure and would otherwise answer with it for ever."""
    Host().install(monkeypatch)
    trust_on_file()
    failed = wire(session, Runner())
    failed.available = False
    built: list[Runner] = []

    def fresh(record: Any, **more: Any) -> Runner:
        built.append(Runner())
        return built[-1]

    monkeypatch.setattr("stokes.run.ssh_runner.SshRunner", fresh)
    reply = session.execute("host.check", host="gpubox")
    assert failed.closed is True and len(built) == 1
    assert reply["ready"] is True


# ------------------------------------------------------------------ what the host has


def test_missing_gpu_things_are_listed_with_fixes_and_the_host_is_still_ready_for_cpu(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    Host().install(monkeypatch)
    trust_on_file()
    bare = {**SOLVERS, "programs": {key: {"path": None} for key in SOLVERS["programs"]}}
    runner = wire(session, Runner(solvers=bare))
    runner.gpus = []
    reply = session.execute("host.check", host="gpubox")
    assert reply["ready"] is True and reply["gpu_ready"] is False
    assert reply["engines"] == []
    missing = {entry["id"]: entry for entry in reply["missing"]}
    assert set(missing) == {"gpu", "gpu_programs"}
    assert "Allwmake" in missing["gpu_programs"]["fix"]
    assert "driver" in missing["gpu"]["fix"]


def test_no_openfoam_is_missing_in_the_agents_own_words(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    Host().install(monkeypatch)
    trust_on_file()
    none = {"openfoam": None, "why": "no supported OpenFOAM install on this host", "programs": {}}
    wire(session, Runner(solvers=none))
    reply = session.execute("host.check", host="gpubox")
    assert reply["ready"] is False
    entry = next(item for item in reply["checks"] if item["id"] == "openfoam")
    assert entry["status"] == "missing"
    assert entry["detail"] == "no supported OpenFOAM install on this host"


# ------------------------------------------------------------------ other hosts


def test_local_skips_the_ssh_steps_and_asks_its_agent(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = Runner()
    runner.attached = None
    HostRegistry.of(session)._runners["local"] = runner  # type: ignore[assignment]
    reply = session.execute("host.check")
    assert reply["host"] == "local" and reply["kind"] == "local"
    assert reply["trusted"] is None and reply["fingerprint"] == ""
    found = statuses(reply)
    assert found["host_key"] == found["login"] == "info"
    assert reply["ready"] is True


def test_an_unknown_host_is_a_mistake_in_the_call(session: Session) -> None:
    with pytest.raises(StokesError) as caught:
        session.execute("host.check", host="nope")
    assert caught.value.code == "run.unknown_host"
