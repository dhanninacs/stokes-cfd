"""Run the jobs of ``.github/workflows/ci.yml`` on this computer, for when GitHub's runners cannot.

    python tools/local_ci.py                    # every job this computer can run
    python tools/local_ci.py --job py3.13       # one job; --job may be repeated
    python tools/local_ci.py --commit my-branch

As in CI, each job starts from a clean checkout of a **commit** and a new virtual environment, so an
uncommitted change is not tested and the working copy is not touched. Unlike CI, a job goes on after
a failed step, to show everything that is wrong at once. The jobs run one after the other, because
the performance budgets fail on a busy computer.

A run covers this operating system only: CI also runs the Python jobs on the other one. The commands
are the workflow's own, and ``tests/test_local_ci.py`` fails when the two differ.

Exit 0: every chosen job ran and passed. 1: something failed. 2: nothing failed, but a job could not
run here (a Python version or Rust is missing). Standard library only, so any Python 3.13 runs it.
"""

from __future__ import annotations

import argparse
import os
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
WINDOWS = sys.platform == "win32"
STEP_TIMEOUT_S = 3600.0
TAIL_LINES = 25
NODE_MAJOR = "24"
RUST = "1.95"
MESHER_DIR = "native/implicit-mesh"
MESHER = "stokes-implicit-mesh" + (".exe" if WINDOWS else "")
PASS, FAIL, NOT_RUN = "pass", "FAIL", "not run"
#: A new environment gets the pip that came with its Python, which can be old enough to fail the
#: vulnerability gate. CI's runners carry a current one.
UPDATE_PIP = ["python", "-m", "pip", "install", "--quiet", "--upgrade", "pip"]


@dataclass(frozen=True)
class Step:
    """Commands as the workflow writes them, run in ``cwd`` until one fails."""

    name: str
    commands: tuple[str, ...]
    cwd: str = "."


GATES = (
    Step("install", ('python -m pip install -e ".[dev,agent,ui,extract,cad]"',)),
    Step("lint", ("ruff check .", "ruff format --check .")),
    Step("types", ("mypy",)),
    Step("tests", ("pytest -q",)),
    Step(
        "gates",
        (
            "python tools/check_forbidden_imports.py",
            "python tools/check_ip.py",
            "python tools/check_no_foam_content.py",
            "python tools/audit_licenses.py",
            "python tools/gen_command_catalogue.py --check",
        ),
    ),
    Step("vulnerabilities", ("python tools/audit_vulnerabilities.py",)),
    Step(
        "front end",
        ("npm ci --no-audit --no-fund", "npm run typecheck", "npm test", "npm run build"),
        cwd="web",
    ),
    Step("js licences", ("python tools/audit_js_licenses.py",)),
)
MESHER_STEPS = (
    Step("install", ('python -m pip install -e ".[dev]"',)),
    Step("toolchain", (f"rustup toolchain install {RUST} --profile minimal",)),
    Step("build", ("cargo build --release --locked", "cargo test --release --locked"), MESHER_DIR),
    Step(
        "licences and advisories",
        (
            "python tools/audit_rust_licenses.py --require",
            "cargo install cargo-audit --locked",
            f"cargo audit --file {MESHER_DIR}/Cargo.lock",
        ),
    ),
    Step("tests", ("pytest -q tests/test_implicit_mesher_binary.py",)),
)


@dataclass(frozen=True)
class Job:
    name: str
    python: str
    steps: tuple[Step, ...]
    needs: str | None = None


JOBS = {
    job.name: job
    for job in (
        Job("py3.13", "3.13", GATES),
        Job("py3.14", "3.14", GATES),
        Job("implicit-mesher", "3.13", MESHER_STEPS, needs="rustup"),
    )
}


@dataclass
class Outcome:
    job: str
    state: str = PASS
    lines: list[str] = field(default_factory=list)


def venv_command(version: str, target: Path) -> list[str] | None:
    """The command that makes a virtual environment of ``version``; None when nothing here can.

    ``uv`` comes last because it may download the interpreter."""
    if sys.version_info[:2] == tuple(int(part) for part in version.split(".")):
        return [sys.executable, "-m", "venv", str(target)]
    launcher = shutil.which("py") if WINDOWS else None
    if launcher is not None and _succeeds([launcher, f"-{version}", "-c", "pass"]):
        return [launcher, f"-{version}", "-m", "venv", str(target)]
    named = shutil.which(f"python{version}")
    if named is not None:
        return [named, "-m", "venv", str(target)]
    uv = shutil.which("uv")
    if uv is not None:
        return [uv, "venv", "--seed", "--python", version, str(target)]
    return None


def _succeeds(argv: list[str]) -> bool:
    return subprocess.run(argv, capture_output=True, check=False, timeout=60).returncode == 0


def job_environment(home: Path) -> dict[str, str]:
    """This computer's environment without what CI would not have: Stokes' own settings (an engine
    named by ``STOKES_FOAMWIN_ENV`` changes what the tests do), another Python environment, and a
    shell that keeps Python from caching what it compiles, which costs every start 40 ms and failed
    the import budget (2026-12-26)."""
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.upper().startswith("STOKES_")
        and key.upper()
        not in {"VIRTUAL_ENV", "PYTHONPATH", "PYTHONHOME", "PYTHONDONTWRITEBYTECODE"}
    }
    tools = home / "cargo-tools"
    folders = [home / "venv" / ("Scripts" if WINDOWS else "bin"), tools / "bin"]
    env["PATH"] = os.pathsep.join([*map(str, folders), env.get("PATH", "")])
    env["CI"] = "true"
    # For the mesher job. The toolchain is chosen here rather than with `rustup default`, and
    # cargo-audit is installed beside the job: neither may change this computer's own Rust.
    env["RUSTUP_TOOLCHAIN"] = RUST
    env["CARGO_INSTALL_ROOT"] = str(tools)
    return env


def adopt_orphans() -> bool:
    """On Linux, become the parent of processes whose own parent died, so :func:`reap_orphans` can
    clear them. In a container PID 1 often never does, and the tests that check a killed process
    is gone then find it still listed. True when this process is now that parent."""
    adopted = False
    if sys.platform == "linux":
        import ctypes

        pr_set_child_subreaper = 36
        adopted = bool(ctypes.CDLL(None).prctl(pr_set_child_subreaper, 1, 0, 0, 0) == 0)
    return adopted


def reap_orphans(keep: int) -> None:
    """Clear every dead child but ``keep``, whose exit code :mod:`subprocess` still has to read.

    Only for a process that is nobody else's: it would take the exit codes of other children."""
    if sys.platform == "linux":
        while True:
            try:
                dead = os.waitid(os.P_ALL, 0, os.WEXITED | os.WNOHANG | os.WNOWAIT)
            except ChildProcessError:
                return
            if dead is None or dead.si_pid == keep:
                return
            os.waitpid(dead.si_pid, 0)


def run_command(
    argv: list[str], cwd: Path, env: dict[str, str], log: Path, reap: bool = False
) -> bool:
    """Run one command with its output added to ``log``; True when it succeeded."""
    program = shutil.which(argv[0], path=env.get("PATH"))
    with log.open("a", encoding="utf-8") as out:
        out.write(f"$ {shlex.join(argv)}\n")
        out.flush()
        if program is None:
            out.write(f"{argv[0]} is not installed\n")
            return False
        process = subprocess.Popen(
            [program, *argv[1:]],
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
        )
        deadline = time.monotonic() + STEP_TIMEOUT_S
        while process.poll() is None:
            if time.monotonic() > deadline:
                process.kill()
                process.wait()
                out.write(f"stopped after {STEP_TIMEOUT_S:.0f} s\n")
                return False
            if reap:
                reap_orphans(process.pid)
            time.sleep(0.05)
        return process.returncode == 0


def place_mesher(checkout: Path, env: dict[str, str]) -> None:
    """Put the built mesher where Stokes looks for it, and name it for the tests."""
    built = checkout / MESHER_DIR / "target" / "release" / MESHER
    placed = checkout / MESHER_DIR / "bin" / MESHER
    placed.parent.mkdir(exist_ok=True)
    shutil.copy2(built, placed)
    env["STOKES_IMPLICIT_MESHER"] = str(placed)


def checkout_commands(repo: Path, commit: str, target: Path) -> list[list[str]]:
    """Put ``commit`` alone in ``target``, as CI's checkout does.

    A fetch of the commit and not a clone: a clone carries the local branches only, and from a
    shallow repository it left out a commit known by its remote branch (``origin/...``)."""
    git = ["git", "-C", str(target)]
    return [
        ["git", "init", "--quiet", str(target)],
        # Protocol 2 serves any commit the repository holds, named by a branch or not.
        [*git, "-c", "protocol.version=2", "fetch", "--quiet", "--depth=1", str(repo), commit],
        [*git, "checkout", "--quiet", "--detach", "FETCH_HEAD"],
    ]


def run_job(
    job: Job, commit: str, work: Path, say: Callable[[str], None], reap: bool = False
) -> Outcome:
    outcome = Outcome(job.name)
    home = work / job.name
    venv = venv_command(job.python, home / "venv")
    missing = f"Python {job.python}" if venv is None else None
    if missing is None and job.needs is not None and shutil.which(job.needs) is None:
        missing = job.needs
    if venv is None or missing is not None:
        outcome.state = NOT_RUN
        outcome.lines.append(f"{missing} is not installed")
        return outcome

    checkout, logs = home / "stokes", home / "logs"
    logs.mkdir(parents=True)
    env = job_environment(home)
    say(f"\n{job.name}")
    setup = [*checkout_commands(REPO, commit, checkout), venv, UPDATE_PIP]
    if not all(run_command(argv, work, env, logs / "setup.log") for argv in setup):
        _failed(outcome, "setup", logs / "setup.log", say)
        return outcome
    for step in job.steps:
        log = logs / f"{step.name.replace(' ', '-')}.log"
        started = time.monotonic()
        good = all(
            run_command(shlex.split(command), checkout / step.cwd, env, log, reap)
            for command in step.commands
        )
        say(f"  {PASS if good else FAIL}  {step.name} ({time.monotonic() - started:.0f} s)")
        if good and job.steps is MESHER_STEPS and step.name == "build":
            place_mesher(checkout, env)
        if not good:
            _failed(outcome, step.name, log, say)
            if step.name in {"install", "toolchain", "build"}:
                say("  the steps after it need it, so they did not run")
                break
    return outcome


def _failed(outcome: Outcome, step: str, log: Path, say: Callable[[str], None]) -> None:
    outcome.state = FAIL
    outcome.lines.append(f"{step}: {log}")
    text = log.read_text(encoding="utf-8", errors="replace").splitlines()
    for line in text[-TAIL_LINES:]:
        say(f"    | {line[:200]}")


def work_folder() -> Path:
    """A new folder for the run, by its full name: Windows may give the temporary folder in its
    short form (``LONGNA~1``), and a test that compares paths then sees two different folders."""
    return Path(tempfile.mkdtemp(prefix="stokes-ci-")).resolve()


def _git(*args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(REPO), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=60,
    )
    if done.returncode != 0:
        raise SystemExit(f"git {args[0]}: {done.stderr.strip()}")
    return done.stdout.strip()


def warnings() -> list[str]:
    """What makes a run here differ from CI, for the reader to weigh."""
    found = []
    if _git("status", "--porcelain"):
        found.append("the working copy has uncommitted changes, which are NOT tested")
    if sys.platform != "win32" and os.geteuid() == 0:
        found.append("running as root: tests about read-only files fail; use a normal user")
    node = shutil.which("node")
    if node is not None:
        version = subprocess.run(
            [node, "--version"], capture_output=True, text=True, check=False, timeout=60
        ).stdout.strip()
        if not version.startswith(f"v{NODE_MAJOR}."):
            found.append(f"Node is {version}; CI uses {NODE_MAJOR}")
    return found


def remove_tree(path: Path) -> None:
    """Delete the run's own folder. Git marks its objects read-only, which stops Windows."""

    def writable_then_again(again: Callable[[str], object], name: str, _: BaseException) -> None:
        Path(name).chmod(stat.S_IWRITE)
        again(name)

    shutil.rmtree(path, onexc=writable_then_again)


def verdict(outcomes: list[Outcome]) -> int:
    states = {outcome.state for outcome in outcomes}
    return 1 if FAIL in states else 2 if NOT_RUN in states else 0


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the CI jobs on this computer.")
    parser.add_argument("--job", action="append", choices=sorted(JOBS), help="default: all")
    parser.add_argument("--commit", default="HEAD", help="a commit or branch (default: HEAD)")
    parser.add_argument("--keep", action="store_true", help="keep the run's folder when it passes")
    options = parser.parse_args(arguments)

    def say(line: str) -> None:
        print(line, flush=True)

    commit = _git("rev-parse", "--verify", f"{options.commit}^{{commit}}")
    say(f"local CI of {commit[:12]} ({_git('log', '-1', '--format=%s', commit)})")
    for warning in warnings():
        say(f"note: {warning}")
    reap = adopt_orphans()
    work = work_folder()
    outcomes = [
        run_job(JOBS[name], commit, work, say, reap) for name in dict.fromkeys(options.job or JOBS)
    ]

    say(f"\nsummary, {sys.platform} only")
    for outcome in outcomes:
        say(f"  {outcome.state:8}{outcome.job}")
        for line in outcome.lines:
            say(f"          {line}")
    code = verdict(outcomes)
    if code == 1 or options.keep:
        say(f"logs and checkouts kept in {work}")
    else:
        remove_tree(work)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
