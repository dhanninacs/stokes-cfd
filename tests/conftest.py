"""Shared fixtures. Only synthetic data; no engines, no display."""

from __future__ import annotations

import gc
import importlib.util
import os
from collections.abc import Generator
from pathlib import Path

import pytest

from stokes.api import Session
from stokes.geometry.errors import CadUnavailable


@pytest.fixture(autouse=True)
def _gpu_memory_is_given_back(request: pytest.FixtureRequest) -> Generator[None]:
    """A `gpu` test's device is freed by a garbage collection, not by `destroy()` alone (see
    `FastRunner._run`): without one, a small GPU ran out of memory part-way through the suite."""
    yield
    if "gpu" in request.keywords:
        gc.collect()


@pytest.fixture(scope="session", autouse=True)
def _isolated_stokes_home(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Point `STOKES_HOME` at a temporary folder for **every** test in the run.

    **Why session-scoped and autouse, rather than per test** (claude-win2, reading 1,
    requirement 2): `project.new` now always creates a folder, so **any** test that creates a
    project writes into the Stokes home unless something redirects it. 55 places set
    `STOKES_HOME` for themselves, and the ones that did not were the ones that broke - measured:
    the mesh fixture created a project in the **developer's real `~/.stokes`**, which showed up
    as an extra folder in a Save-as assertion.

    A guard that depends on each test remembering is not a guard. This sets it once, for the
    process, and `tests/test_no_real_home_writes.py` asserts the real folder is untouched - so a
    test that unsets the variable fails rather than quietly writing where it should not.

    **`STOKES_AGENT_STATE_DIR` too**, for the same reason at one remove: the agent writes a
    secret and a session record there, and a test that started one left them in the real folder.
    """
    folder = tmp_path_factory.mktemp("stokes-home")
    os.environ["STOKES_HOME"] = str(folder)
    os.environ["STOKES_AGENT_STATE_DIR"] = str(folder / "agent")
    # **`STOKES_USER_HOME` too, since 2026-10-17.** The visible root - where projects and sample
    # copies now go - is `<Documents>/Stokes`, and Documents is the USER'S OWN directory. Without
    # this the suite would create real projects in the developer's Documents folder: measured, a
    # gate test failed because a project it created was outside its temporary root, which is the
    # guard working. One line here keeps every test in its temp root, and it is the same argument as
    # the comment above: a guard that depends on each test remembering is not a guard.
    os.environ["STOKES_USER_HOME"] = str(folder / "user")
    # Stokes Cloud is off: a test must never open the developer's browser at a sign-in page, read
    # their credential store or call the real service. Its own tests name a stand-in instead.
    os.environ["STOKES_CLOUD_API"] = "off"
    return folder


@pytest.fixture
def session(tmp_path: Path) -> Session:
    """A session with a fresh project saved under ``tmp_path``."""
    s = Session(journal_path=tmp_path / "journal.jsonl")
    s.execute("project.new", name="demo", path=str(tmp_path / "demo"))
    return s


@pytest.fixture
def velocity_parameter(session: Session) -> Session:
    session.execute("parameter.define", name="U_in", dimension="velocity", value="2 [m/s]")
    session.execute("parameter.define", name="rho", dimension="density", value="1.2 [kg/m**3]")
    return session


#: Optional extras CI does not install (it runs `pip install -e ".[dev,agent]"`), by top module.
OPTIONAL_EXTRAS = {"OCP": "cad", "vtkmodules": "extract"}


def _needed_extra(error: BaseException) -> str | None:
    """The top module of an optional extra that ``error`` says is missing, if it is."""
    if isinstance(error, CadUnavailable):
        return "OCP"
    if isinstance(error, ModuleNotFoundError) and error.name:
        top = error.name.split(".")[0]
        return top if top in OPTIONAL_EXTRAS else None
    return None


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(
    item: pytest.Item, call: pytest.CallInfo[None]
) -> Generator[None, pytest.TestReport, pytest.TestReport]:
    """A test that fails only because an optional extra is not installed is SKIPPED, as
    ``pytest.importorskip`` would make it, naming the extra.

    **Why a hook** (2026-12-22): CI installs no `cad` or `extract` extra, and while mypy kept CI
    red for weeks 156 tests came to need one without skipping - most through
    ``tools.e2e_support.duct_project``, whose ``operation.create`` raises :class:`CadUnavailable`.
    Fifty files skip by hand; this does the same for the rest at the one place the error
    surfaces. It acts **only when the module truly cannot be imported here**, so on a computer with
    the extras every such test runs and fails as before. A test whose extra is missing one step
    removed (the demo built without parts, a VTK thread) cannot be recognised from its error and
    still calls ``pytest.importorskip`` itself.
    """
    report = yield
    if not report.failed or call.excinfo is None:
        return report
    module = _needed_extra(call.excinfo.value)
    if module is None or importlib.util.find_spec(module) is not None:
        return report
    report.outcome = "skipped"
    reason = f"Skipped: needs the {OPTIONAL_EXTRAS[module]!r} extra ({module} is not installed)"
    report.longrepr = (str(item.path), item.location[1] or 0, reason)
    return report


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Skip every `engine` test unless `STOKES_ENGINE_TESTS=1` (testing.md promises this hook).

    Engine tests drive real OpenFOAM, which is only present on a machine that has it installed.
    Without the hook they would fail on a laptop and in CI rather than skip, and a failing gate that
    is really a missing dependency teaches people to ignore the gate.
    """
    _skip_what_this_host_cannot_test(items)
    _skip_gpu_tests_without_a_gpu(items)
    if os.environ.get("STOKES_ENGINE_TESTS") == "1":
        return
    skip = pytest.mark.skip(reason="engine test: set STOKES_ENGINE_TESTS=1 to run")
    for item in items:
        if "engine" in item.keywords:
            item.add_marker(skip)


def _skip_gpu_tests_without_a_gpu(items: list[pytest.Item]) -> None:
    """Skip every `gpu` test (Fast mode, ADR-0047) unless a hardware adapter opens: CI has none, and
    a GPU that is not there is a missing dependency, not a failure. `STOKES_GPU_TESTS=0` skips them
    on a machine that has one. The adapter is probed once, only when a `gpu` test was collected."""
    wanted = [item for item in items if "gpu" in item.keywords]
    if not wanted:
        return
    reason = ""
    if os.environ.get("STOKES_GPU_TESTS") == "0":
        reason = "gpu test: STOKES_GPU_TESTS=0"
    else:
        from stokes.errors import StokesError
        from stokes.fast.device import open_device

        try:
            device, _info = open_device()
            device.destroy()
        except StokesError as exc:
            reason = f"gpu test: {exc.message}"
    if reason:
        skip = pytest.mark.skip(reason=reason)
        for item in wanted:
            item.add_marker(skip)


#: Tests whose subject is a POSIX file mode or the OpenSSH tunnel, which Windows does not have.
POSIX_ONLY: tuple[str, ...] = (
    "owner_only",
    "test_ssh_host_trust.py",
    "test_the_option_list_pins_everything_a_config_could_choose",
)


def _can_symlink() -> bool:
    """Whether this account may create symlinks (Windows needs a privilege or developer mode)."""
    import tempfile

    try:
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "link").symlink_to(Path(folder) / "target")
    except OSError:
        return False
    return True


def _skip_what_this_host_cannot_test(items: list[pytest.Item]) -> None:
    """Skip, with the reason, the tests that need a POSIX mode, an OpenSSH tunnel or a symlink.

    Each of them tests a guard that exists for those things, so on a host without them there is
    nothing to measure; the reason names the missing capability rather than failing the gate.
    """
    symlinks = _can_symlink()
    for item in items:
        name = item.nodeid.lower()
        if os.name == "nt" and any(word.lower() in name for word in POSIX_ONLY):
            item.add_marker(
                pytest.mark.skip(reason="needs POSIX file modes or OpenSSH (not Windows)")
            )
        elif not symlinks and (
            "symlink" in name or "a_link" in name or "escapes_the_parent" in name
        ):
            item.add_marker(pytest.mark.skip(reason="symlinks need a privilege on this host"))
