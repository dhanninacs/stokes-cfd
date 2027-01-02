"""A step is launched again when the MPI launcher broke off before the program said a word."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from stokes_agent import jobs, mpi_launch
from stokes_agent.jobs import JobStore, Step

from .test_agent_jobs_limits import run_to_done, store

__all__ = ["store"]  # the fixture

#: As Microsoft's mpiexec wrote it on a busy computer, twice on 2027-01-02.
BROKEN = (
    b"ERROR: Failed to post close command error 1717\r\n"
    b"ERROR: unable to tear down the job tree. exiting...\r\n"
)


class Said:
    """A finished process that wrote ``text`` and ended with ``code``."""

    pid = 4242

    def __init__(self, output: Any, text: bytes, code: int) -> None:
        output.write(text)
        output.flush()
        self.returncode = code

    def poll(self) -> int:
        return self.returncode


@pytest.mark.parametrize(
    ("said", "state", "launches"),
    [
        ([(BROKEN, -1), (b"Time = 1s\n\nEnd\n", 0)], "done", 2),
        ([(BROKEN, -1)] * 5, "failed", mpi_launch.ATTEMPTS),
        # The program had started: its failure is its own
        ([(b"Time = 1s\n" + BROKEN, -1)] * 2, "failed", 1),
        ([(b"", -1)] * 2, "failed", 1),
    ],
)
def test_only_a_broken_start_is_made_again(
    store: JobStore,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    said: list[tuple[bytes, int]],
    state: str,
    launches: int,
) -> None:
    made: list[list[str]] = []

    def launch(argv: list[str], _cwd: Path, _env: dict[str, str], output: Any) -> Said:
        made.append(argv)
        return Said(output, *said[len(made) - 1])

    monkeypatch.setattr(jobs, "_launch", launch)
    monkeypatch.setattr(jobs, "mpi_launcher", lambda _engine: "mpiexec")
    monkeypatch.setattr(mpi_launch, "PAUSE_S", 0.0)
    for name in ("foamRun", "foamRun.exe"):
        program = tmp_path / "bin" / name
        program.write_bytes(b"")
        program.chmod(0o755)
    step = Step("solve", ("foamRun",), ranks=2)
    job = store.create({"system/controlDict": "x"}, [step])
    ended = run_to_done(store, job)
    assert (ended["state"], len(made)) == (state, launches)
    assert all(argv == made[0] and argv[0] == "mpiexec" for argv in made)
    assert (store.job_dir(job) / "log.solve").read_bytes() == said[launches - 1][0]


def test_a_long_log_is_not_the_launchers(tmp_path: Path) -> None:
    log = tmp_path / "log.solve"
    assert not mpi_launch.gave_up(log)
    log.write_bytes(BROKEN)
    assert mpi_launch.gave_up(log)
    log.write_bytes(BROKEN * 100)
    assert not mpi_launch.gave_up(log)
