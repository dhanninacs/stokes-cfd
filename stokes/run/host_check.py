"""Is this host ready? One walk through the host contract, with what is missing (ADR-0062, M2).

`host.check` answers the question a person or an assistant setting a host up keeps asking, in one
reply: can it be reached, is its key trusted, is an agent running or startable, what does the
agent say it has, and for each thing that is not right, what to do about it.

**It reports; it never trusts.** An untrusted host's fingerprint is in the reply so it can be
compared with what whoever runs the machine says. Nothing here writes `known_hosts`, and the
reply says in words that the confirmation is a person's: a caller that read the fingerprint from
this reply and handed it straight to `host.trust` would have trusted the network (ADR-0062
decision 7).

**It stops where going on would mislead.** The steps depend on each other in order - no key
check without reaching the host, no login without a trusted key, no agent without a login - so
the first one that fails ends the SSH part, and the later ones are listed as `skipped` rather
than left out: a reader sees the whole list every time.

The contract this walks is `docs/protocol/host-contract.md`. Headless: no Qt, no VTK.
"""

from __future__ import annotations

import shutil
import sys
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from stokes.engines.catalogue import ENGINE_PROGRAMS as _CATALOGUE_PROGRAMS
from stokes.log import fields, get_logger

if TYPE_CHECKING:  # pragma: no cover - typing only
    from stokes.run.hosts import HostRegistry
    from stokes.run.ssh_hosts import SshHost

log = get_logger(__name__)

Status = Literal["ok", "missing", "action", "skipped", "info"]

#: The steps, in the order they are walked and listed.
STEPS: tuple[str, ...] = (
    "ssh_client",
    "identity",
    "reachable",
    "host_key",
    "login",
    "agent",
    "agent_package",
    "agent_info",
    "openfoam",
    "gpu_programs",
    "gpu",
)
#: The program each GPU or coupled engine solves with, by engine: the engine catalogue's
#: (`stokes.engines.catalogue.ENGINE_PROGRAMS`), so the host check and the engine list agree.
#: `coupled.gpu` is gpuSimpleFoam's coupled mode (ADR-0055).
ENGINE_PROGRAMS: dict[str, str] = {
    engine: programs[-1]
    for engine, programs in _CATALOGUE_PROGRAMS.items()
    if engine.startswith(("gpu.", "coupled."))
}
#: How long the agent may take to answer `agent.info` with its solvers (it sources a bashrc).
INFO_TIMEOUT_S = 90.0
#: What to say about confirming a fingerprint, in one place so every reply says the same thing.
CONFIRM_HINT = (
    "Ask whoever runs the machine for its ed25519 host key fingerprint (on the host: "
    "`ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`), compare it with the one shown here, "
    "and only then call host.trust with the host and that fingerprint. The person confirms it; "
    "a fingerprint read from this reply alone confirms nothing."
)


@dataclass
class Report:
    """What a check found, built up step by step."""

    host: str
    kind: str
    checks: list[dict[str, Any]] = field(default_factory=list)
    facts: dict[str, Any] = field(default_factory=dict)

    def add(self, step: str, status: Status, detail: str, fix: str = "") -> None:
        self.checks.append({"id": step, "status": status, "detail": detail, "fix": fix})

    def done(self, step: str) -> bool:
        return any(entry["id"] == step for entry in self.checks)

    def skip_rest(self, why: str) -> None:
        """List every step not yet walked as `skipped`, so the reply always has the whole list."""
        for step in STEPS:
            if not self.done(step):
                self.add(step, "skipped", why)

    def status(self, step: str) -> str:
        return next((entry["status"] for entry in self.checks if entry["id"] == step), "skipped")


def check_host(registry: HostRegistry, name: str, *, connect: bool = True) -> dict[str, Any]:
    """Walk the contract for one host and return the reply of `host.check`.

    ``connect=False`` stops before anything that needs a running agent: with no agent recorded on
    the host, asking it what it has would start one, and a caller may want to look first.
    """
    record = _ssh_record(registry, name)
    kind = "ssh" if record is not None else ("local" if name == "local" else "wsl")
    report = Report(host=name, kind=kind)
    # A runner that failed earlier would answer with the earlier failure.
    registry.retry(name)
    reachable = True
    if record is not None:
        reachable = _ssh_steps(report, record)
    else:
        for step in ("ssh_client", "identity", "reachable", "host_key", "login"):
            report.add(step, "info", "not an SSH host: this computer reaches it directly")
    if reachable:
        _agent_steps(report, registry, name, record, connect)
    reply = _reply(report)
    registry.remember_check(name, _summary(reply))
    log.info("host checked", extra=fields(host=name, ready=reply["ready"]))
    return reply


def _ssh_record(registry: HostRegistry, name: str) -> SshHost | None:
    """The host's SSH record, or None for `local` and a WSL host. An unknown name raises."""
    from stokes.run.errors import UnknownHost

    if name not in registry.host_names():
        known = ", ".join(registry.host_names())
        raise UnknownHost(
            f"no host {name!r}; known: {known}",
            details={"code": "run.unknown_host", "host": name, "known": registry.host_names()},
        )
    from stokes.run.ssh_hosts import read_hosts

    return next((entry for entry in read_hosts() if entry.name == name), None)


# ---------------------------------------------------------------------------- the SSH part


def _ssh_steps(report: Report, record: SshHost) -> bool:
    """Client, identity, reachability, host key and login. Whether the host can be logged in to."""
    from stokes.run import ssh

    missing = [tool for tool in ("ssh", "ssh-keyscan", "ssh-keygen") if shutil.which(tool) is None]
    if missing:
        report.add(
            "ssh_client",
            "missing",
            f"this computer has no {', '.join(missing)}",
            "Install the OpenSSH client (Windows: Settings > Optional features > OpenSSH Client).",
        )
        report.skip_rest("this computer has no SSH client")
        return False
    report.add("ssh_client", "ok", "the OpenSSH client is installed")
    identity_ok = _identity_step(report, record)

    try:
        key_line, fingerprint = ssh.scan_host_key(record)
    except ssh.SshError as exc:
        report.add(
            "reachable",
            "missing",
            f"{record.host} port {record.port} did not present an ed25519 host key: {exc}",
            "Check the address and port (host.remove, then host.add), that the machine is on and "
            "its SSH server is running, and that it has an ed25519 host key.",
        )
        report.skip_rest("the host could not be reached")
        return False
    report.add("reachable", "ok", f"{record.host} port {record.port} answers")
    report.facts["fingerprint"] = fingerprint

    trusted = _host_key_step(report, record, key_line, fingerprint)
    report.facts["trusted"] = trusted
    if not trusted:
        report.skip_rest("the host's key is not trusted, so nothing was sent to it")
        return False
    if not identity_ok:
        report.skip_rest("the identity file is missing, so a login was not attempted")
        return False
    try:
        ssh.run_remote(record, ["true"])
    except ssh.SshError as exc:
        report.add("login", "missing", str(exc), _login_fix(exc.code, record))
        report.skip_rest("the login was refused")
        return False
    report.add("login", "ok", f"key login as {record.user} works")
    return True


def _identity_step(report: Report, record: SshHost) -> bool:
    """The identity file the record names. Whether a login is worth attempting."""
    identity = record.identity
    if identity is None:
        report.add(
            "identity",
            "info",
            "the record names no key, so ssh offers this account's default identities",
            "host.keygen makes a key for Stokes hosts; give its path as `key` in host.add.",
        )
        return True
    if not identity.is_file():
        report.add(
            "identity",
            "missing",
            f"the key file {record.key} does not exist on this computer",
            "Call host.keygen (or point the record at a key that exists: host.remove, then "
            "host.add with `key`).",
        )
        return False
    report.add("identity", "ok", f"the key file {record.key} exists")
    return True


def _host_key_step(report: Report, record: SshHost, key_line: str, fingerprint: str) -> bool:
    """Compare the key the host presents with the one on file. Whether it is the trusted one."""
    from stokes.run import ssh
    from stokes.run.ssh_hosts import known_hosts_path

    try:
        text = known_hosts_path().read_text(encoding="utf-8")
    except OSError:
        text = ""
    held = ssh._held_keys(text, record)
    if not held:
        report.add(
            "host_key",
            "action",
            f"{record.name} is not trusted yet; it presents {fingerprint}",
            CONFIRM_HINT,
        )
        return False
    if key_line.strip() not in {line.strip() for line in held}:
        report.add(
            "host_key",
            "missing",
            f"{record.name} presents {fingerprint}, which is NOT the key on file. This is what "
            "an interception looks like.",
            "Do not continue until whoever runs the machine confirms it was rebuilt and gives "
            "you the new fingerprint; then host.trust with that fingerprint and replace=true.",
        )
        return False
    report.add("host_key", "ok", f"the key on file matches ({fingerprint})")
    return True


def _login_fix(code: str, record: SshHost) -> str:
    if code == "host.auth_failed":
        return (
            f"Install the public key in ~/.ssh/authorized_keys of {record.user} on the host "
            "(host.keygen returns the line to add), and check the record's `user` and `key`."
        )
    if code in ("host.key_unknown", "host.key_changed"):
        return CONFIRM_HINT
    if code in ("host.unreachable", "host.ssh_timeout"):
        return "Check the network path to the host and that its SSH server accepts connections."
    return "Run the same ssh command by hand to see the server's own message."


# ---------------------------------------------------------------------------- the agent part


def _agent_steps(
    report: Report,
    registry: HostRegistry,
    name: str,
    record: SshHost | None,
    connect: bool,
) -> None:
    """Which agent is there, what it says it is, and what the host has."""
    running = True
    if record is not None:
        running = _recorded_agent_step(report, record)
        if report.status("agent") == "missing":
            report.skip_rest("the agent on the host cannot be used as it is")
            return
        startable = _package_step(report, record, running)
        if not running and not startable:
            report.skip_rest("no agent is running and none can be started")
            return
    else:
        report.add("agent", "info", "the agent is started by this computer when it is needed")
        report.add("agent_package", "ok", "the agent is part of this installation")
    if not connect:
        report.skip_rest("not asked: connect was false")
        return
    info = _ask_agent(report, registry, name)
    if info is None:
        report.skip_rest("the agent did not answer")
        return
    _solver_steps(report, info)
    _gpu_steps(report, registry, name)


def _recorded_agent_step(report: Report, record: SshHost) -> bool:
    """What `session.json` on the host says. Whether an agent is running there."""
    from stokes.run import ssh

    try:
        recorded = ssh.remote_session(record)
        found = ssh.running_agent(record, None, recorded)
    except ssh.SshError as exc:
        report.add(
            "agent",
            "missing",
            str(exc),
            "Update stokes_agent on the host and restart the agent there."
            if exc.code == "host.agent_protocol"
            else "Run host.check again; if it repeats, look at ~/.stokes/agent on the host.",
        )
        return False
    if found is None:
        report.facts["agent"] = {"running": False}
        report.add(
            "agent",
            "info",
            "no agent is running on the host; Stokes starts one on first use, and it exits after "
            "twelve idle hours",
            "For a host that should stay ready, run the agent as a service with --no-idle-exit "
            "(deploy/systemd/stokes-agent.service).",
        )
        return False
    supervised = found.get("supervised") is True
    report.facts["agent"] = {
        "running": True,
        "pid": found.get("pid"),
        "supervised": supervised,
        "protocol": found.get("protocol"),
    }
    report.add(
        "agent",
        "ok",
        "an agent is running on the host"
        + (
            " as a supervised service"
            if supervised
            else " (started by a client; it exits when idle)"
        ),
    )
    return True


def _package_step(report: Report, record: SshHost, running: bool) -> bool:
    """Whether the record's interpreter can import the agent. Needed only to START one."""
    from stokes.run import ssh

    try:
        ssh.check_agent_importable(record)
    except ssh.SshError as exc:
        if running:
            report.add(
                "agent_package",
                "info",
                f"{record.python} on the host cannot import stokes_agent, which matters only if "
                "the running agent stops: Stokes could not start another",
                "Point the record's `python` at the interpreter the agent runs in.",
            )
            return False
        report.add(
            "agent_package",
            "missing",
            str(exc),
            "Install the stokes-cfd wheel with the `agent` extra for that interpreter (Python "
            "3.13 or later), or set the record's `python` to an interpreter that has it.",
        )
        return False
    report.add("agent_package", "ok", f"{record.python} on the host can import stokes_agent")
    return True


def _ask_agent(report: Report, registry: HostRegistry, name: str) -> dict[str, Any] | None:
    """`agent.info` with the solvers, through the host's runner. None when it does not answer."""
    from stokes.errors import StokesError

    runner = registry.runner(name)
    if not runner.available:
        report.add("agent_info", "missing", runner.why, "See the earlier steps.")
        return None
    predates = False
    try:
        try:
            info = runner.call("agent.info", timeout=INFO_TIMEOUT_S, solvers=True)
        except StokesError as exc:
            if "bad parameters" not in str(exc):
                raise
            # An agent older than ADR-0062 has no `solvers` parameter: ask it the old way.
            predates = True
            info = runner.call("agent.info", timeout=INFO_TIMEOUT_S)
    except (StokesError, TimeoutError) as exc:
        report.add(
            "agent_info",
            "missing",
            f"the agent did not answer: {str(exc)[:300]}",
            "Look at ~/.stokes/agent/agent.log on the host (or the service's log), then run "
            "host.check again.",
        )
        return None
    if not isinstance(info, dict):
        report.add("agent_info", "missing", "the agent's answer was not a record", "")
        return None
    report.facts["attached"] = getattr(runner, "attached", None)
    known = report.facts.setdefault("agent", {})
    known.update(
        running=True,
        agent=info.get("agent"),
        version=info.get("version"),
        protocol=info.get("protocol"),
        python=info.get("python"),
        supervised=info.get("supervised"),
        idle_exit=info.get("idle_exit"),
    )
    if predates:
        report.add(
            "agent_info",
            "action",
            f"{info.get('agent')} answers but predates the solver report",
            "Update stokes_agent on the host and restart the agent; until then this check "
            "cannot say which GPU programs it has.",
        )
    else:
        report.add(
            "agent_info",
            "ok",
            f"{info.get('agent')}, protocol {info.get('protocol')}, Python {info.get('python')}",
        )
    return info


def _solver_steps(report: Report, info: dict[str, Any]) -> None:
    """OpenFOAM and the GPU programs, from `agent.info`'s `solvers`."""
    solvers = info.get("solvers")
    if not isinstance(solvers, dict):
        report.add("openfoam", "skipped", "the agent did not report its solvers")
        report.add("gpu_programs", "skipped", "the agent did not report its solvers")
        return
    report.facts["solvers"] = solvers
    openfoam = solvers.get("openfoam")
    if not isinstance(openfoam, dict):
        report.add(
            "openfoam",
            "missing",
            str(solvers.get("why") or "no OpenFOAM install was found on the host"),
            "Install OpenFOAM Foundation 14 on the host, or set STOKES_OPENFOAM_BASHRC in the "
            "agent's environment to its etc/bashrc.",
        )
    elif not openfoam.get("supported"):
        report.add(
            "openfoam",
            "missing",
            f"{openfoam.get('project')} {openfoam.get('version')} ({openfoam.get('flavour')}) "
            "is not a version Stokes drives",
            "Install OpenFOAM Foundation 14 on the host.",
        )
    else:
        report.add("openfoam", "ok", f"OpenFOAM {openfoam.get('version')} (Foundation)")
    programs = solvers.get("programs")
    programs = programs if isinstance(programs, dict) else {}
    present = sorted(name for name, entry in programs.items() if _has(entry))
    absent = sorted(
        program for program in set(ENGINE_PROGRAMS.values()) if not _has(programs.get(program))
    )
    report.facts["engines"] = sorted(
        engine for engine, program in ENGINE_PROGRAMS.items() if _has(programs.get(program))
    )
    if "gpuSimpleFoam" in present:
        detail = "present: " + ", ".join(present)
        if absent:
            detail += "; not present: " + ", ".join(absent)
        report.add("gpu_programs", "ok", detail)
    else:
        report.add(
            "gpu_programs",
            "missing",
            "gpuSimpleFoam is not on the install's PATH"
            + (f" (present: {', '.join(present)})" if present else ""),
            _GPU_PROGRAMS_FIX_WINDOWS if _native_windows(report) else _GPU_PROGRAMS_FIX,
        )


_GPU_PROGRAMS_FIX = (
    "Build the public gpuSimpleFoam repository on the host with ./Allwmake (OpenFOAM 14 "
    "sourced, CUDA 12, AMGX_DIR set to an AmgX 2.5 prefix, GS_CUDA_ARCH naming the "
    "card's compute capability), then restart the agent."
)
#: On this Windows computer the GPU programs come with FoamWin, in its `bin/amgx` folder.
_GPU_PROGRAMS_FIX_WINDOWS = (
    "Install FoamWin v14.0.0-win.13 or later (Settings > Compute offers the download); its "
    "bin/amgx folder holds the GPU programs."
)


def _native_windows(report: Report) -> bool:
    """Whether the host is this computer and this computer runs Windows."""
    return report.kind == "local" and sys.platform == "win32"


def _has(entry: Any) -> bool:
    return isinstance(entry, dict) and bool(entry.get("path"))


def _gpu_steps(report: Report, registry: HostRegistry, name: str) -> None:
    """The cards the host's probe lists."""
    answer = registry.probe(name, refresh=True)
    probed = answer.get("record")
    gpus = probed.get("gpus") if isinstance(probed, dict) else None
    if not isinstance(probed, dict):
        report.add("gpu", "skipped", str(answer.get("why") or "the host's probe did not answer"))
        return
    if not isinstance(gpus, list):
        report.add(
            "gpu",
            "action",
            "the agent's probe does not list GPUs (it predates the GPU report)",
            "Update stokes_agent on the host and restart the agent.",
        )
        return
    report.facts["gpus"] = gpus
    if not gpus:
        report.add(
            "gpu",
            "missing",
            "no NVIDIA GPU was reported (nvidia-smi is not on the agent's PATH, or it listed none)",
            "This computer needs an NVIDIA card and its driver for the GPU engines; the CPU "
            "engines run without one."
            if _native_windows(report)
            else "Install the NVIDIA driver on the host; in a container, start it with the NVIDIA "
            "Container Toolkit (`--gpus all`). Then restart the agent: it asks once per start.",
        )
        return
    cards = ", ".join(
        f"{card.get('name')} ({float(card.get('memory_bytes') or 0) / 1e9:.0f} GB, compute "
        f"capability {card.get('compute_capability')}, driver {card.get('driver')})"
        for card in gpus
        if isinstance(card, dict)
    )
    report.add(
        "gpu",
        "ok",
        cards,
        "Whether the GPU programs were built for this compute capability is not checked on the "
        "host: a program built without it fails when it starts.",
    )


# ---------------------------------------------------------------------------- the reply


def _reply(report: Report) -> dict[str, Any]:
    """The reply of `host.check`: the steps, the facts, and what is missing with its fix."""
    # Always in the contract's order, whichever order the walk filled them in.
    report.checks.sort(key=lambda entry: STEPS.index(entry["id"]))
    statuses = {entry["id"]: entry["status"] for entry in report.checks}
    answered = statuses.get("agent_info") in ("ok", "action")
    ready = answered and statuses.get("openfoam") == "ok"
    gpu_ready = ready and statuses.get("gpu") == "ok" and statuses.get("gpu_programs") == "ok"
    missing = [
        {"id": entry["id"], "what": entry["detail"], "fix": entry["fix"]}
        for entry in report.checks
        if entry["status"] in ("missing", "action")
    ]
    facts = report.facts
    return {
        "host": report.host,
        "kind": report.kind,
        "ready": ready,
        "gpu_ready": gpu_ready,
        "trusted": facts.get("trusted") if report.kind == "ssh" else None,
        "fingerprint": facts.get("fingerprint", ""),
        "confirm": CONFIRM_HINT if facts.get("trusted") is False else "",
        "attached": facts.get("attached"),
        "agent": facts.get("agent") or {},
        "solvers": facts.get("solvers"),
        "engines": facts.get("engines") or [],
        "gpus": facts.get("gpus") or [],
        "checks": report.checks,
        "missing": missing,
    }


def _summary(reply: dict[str, Any]) -> dict[str, Any]:
    """What is kept of a check, and nothing that identifies more than the host."""
    return {
        "ready": reply["ready"],
        "gpu_ready": reply["gpu_ready"],
        "engines": list(reply["engines"]),
        "gpus": [
            {
                "name": card.get("name"),
                "memory_bytes": card.get("memory_bytes"),
                "compute_capability": card.get("compute_capability"),
            }
            for card in reply["gpus"]
            if isinstance(card, dict)
        ],
    }
