"""The processes that read results with VTK (`stokes_agent.reader_process`, ADR-0075).

VTK holds the interpreter's lock inside its calls, so a read in the agent's own process stopped the
whole server for minutes (2026-12-30). What is held here: the agent's process never loads VTK,
whatever it is asked to read, and a reader that fails or dies is an error and not a hang."""

from __future__ import annotations

import json
import multiprocessing
import os
import subprocess
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import msgpack
import pytest

from stokes.errors import StokesError
from stokes_agent import reader_process, reads
from stokes_agent.extract import AgentBadParams, AgentTooLarge


@pytest.fixture(autouse=True)
def no_readers_left() -> Iterator[None]:
    yield
    reader_process.shutdown()


#: Every method that reads a finished job, asked of an agent whose job is the one-hexahedron case.
#: The store is a stand-in: what is tested is where the reading happens.
ASK_EVERYTHING = """
import asyncio, json, sys
from pathlib import Path
from stokes_agent.server import AgentServer

class Store:
    def __init__(self, folder): self.folder = folder
    def status(self, job): return {"state": "done"}
    def job_dir(self, job): return self.folder
    def recorded_artifact(self, job, name): return None
    def record_artifact(self, job, name, size, sha256): pass
    def forget_artifacts(self, job, names): pass

async def main(folder):
    server = AgentServer(jobs=Store(folder))
    plane = {"origin": [0.5, 0.5, 0.5], "normal": [0.0, 0.0, 1.0]}
    asked = {
        "surfaces": server._extract_surfaces("j"),
        "fields": server._extract_fields("j"),
        "slice": server._slice_cut("j", plane),
        "iso": server._iso_cut("j", "p", 5.0),
        "trace": server._stream_trace("j", seeds=[[0.5, 0.5, 0.5]]),
        "sample": server._vector_sample("j", 10),
        "mesh": server._mesh_cut("j", plane),
        "export": server._job_export("j", "0123456789ab", ["vtk"], "latest"),
    }
    said = {}
    for name, work in asked.items():
        try:
            said[name] = sorted(await work)
        except Exception as exc:
            said[name] = f"{type(exc).__name__}: {exc}"
    said["loaded"] = sorted(name for name in sys.modules if name.startswith("vtk"))
    print(json.dumps(said))

if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
"""


def test_the_agents_own_process_never_loads_vtk(tmp_path: Path) -> None:
    pytest.importorskip("vtkmodules")
    from tests.test_agent_fields import write_case

    case = tmp_path / "hex"
    write_case(case)
    script = tmp_path / "ask.py"
    script.write_text(ASK_EVERYTHING, encoding="utf-8")
    done = subprocess.run(
        [sys.executable, str(script), str(case)],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)},
    )
    assert done.returncode == 0, done.stderr
    said = json.loads(done.stdout)
    assert said.pop("loaded") == [], "VTK was loaded in the process that answers the clients"
    failed = {name: answer for name, answer in said.items() if isinstance(answer, str)}
    assert not failed
    assert {"artifact", "size", "sha256", "patches", "cached"} == set(said["surfaces"])
    assert {"time", "times", "units", "patches", "slice"} <= set(said["fields"])


def test_a_read_that_fails_is_the_error_it_was_and_the_reader_stays(tmp_path: Path) -> None:
    pytest.importorskip("vtkmodules")
    missing = {"job_dir": str(tmp_path), "cad_files": [str(tmp_path / "no.stl")]}
    rest = {"characteristic_length": 1.0, "cad_volume": None, "cell_size": None}
    with pytest.raises(AgentBadParams):
        reader_process.run("mesh_fidelity", {**missing, **rest})
    first = [reader.process.pid for reader in reader_process._pool.idle]
    with pytest.raises(ValueError, match="include must name"):
        reader_process.run(
            "export",
            {
                "job_dir": str(tmp_path),
                "token": "0123456789ab",
                "include": ["nonsense"],
                "times": "none",
                "fluent": None,
            },
        )
    assert [reader.process.pid for reader in reader_process._pool.idle] == first
    # A mistake nobody expects is a typed error too.
    with pytest.raises(reader_process.ReaderFailed):
        reader_process.run("no_such_read", {})


def test_a_reader_that_died_while_it_waited_is_replaced(tmp_path: Path) -> None:
    pytest.importorskip("vtkmodules")
    ask: dict[str, Any] = {"job_dir": str(tmp_path / "gone"), "cad_files": ["x"]}
    ask |= {"characteristic_length": 1.0, "cad_volume": None, "cell_size": None}
    with pytest.raises(AgentBadParams):
        reader_process.run("mesh_fidelity", ask)
    (waiting,) = reader_process._pool.idle
    waiting.process.kill()
    waiting.process.join(10)
    with pytest.raises(AgentBadParams):
        reader_process.run("mesh_fidelity", ask)
    (after,) = reader_process._pool.idle
    assert after is not waiting
    assert reader_process._pool.count == 1


class Scripted:
    """A reader whose frames are written by the test, then its pipe is closed."""

    def __init__(self, *frames: dict[str, Any], stay: bool = False) -> None:
        self.conn, self.theirs = multiprocessing.Pipe()
        self.process = self
        self.exitcode = -11
        self.reads = 0
        for frame in frames:
            self.theirs.send_bytes(msgpack.packb(frame))
        if not stay:
            threading.Thread(target=self._take_the_read_and_end, daemon=True).start()

    def _take_the_read_and_end(self) -> None:
        self.theirs.recv_bytes()
        self.theirs.close()

    def join(self, _seconds: float) -> None: ...


def ask(reader: Scripted, **kwargs: Any) -> dict[str, Any]:
    given: dict[str, Any] = {"progress": None, "stop": None, "timeout": 5.0} | kwargs
    return reader_process._ask(reader, {"read": "surfaces", "params": {}}, **given)  # type: ignore[arg-type]


def test_a_crash_in_the_middle_of_a_read_is_an_error() -> None:
    with pytest.raises(reader_process.ReaderFailed, match="exit code -11"):
        ask(Scripted({"type": "started"}))


def test_a_read_that_hangs_is_given_up() -> None:
    with pytest.raises(reader_process.ReaderFailed, match="took over"):
        ask(Scripted({"type": "started"}, stay=True), timeout=0.2)


def test_progress_comes_through_and_a_stop_is_passed_on() -> None:
    reader = Scripted(
        {"type": "started"},
        {"type": "progress", "stage": "pack", "fraction": 0.5},
        {"type": "answer", "answer": {"n": 1}},
        stay=True,
    )
    seen: list[tuple[str, float]] = []
    stop = threading.Event()
    stop.set()
    assert ask(reader, progress=lambda *step: seen.append(step), stop=stop) == {"n": 1}
    assert seen == [("pack", 0.5)]
    sent = [msgpack.unpackb(reader.theirs.recv_bytes()) for _ in range(2)]
    assert sent[1] == {"stop": True}


def test_an_error_keeps_its_class_its_code_and_its_details() -> None:
    frame = {"message": "too big", "details": {"bytes": 3}, "trace": "", "code": "agent.too_large"}
    known = reader_process._error({**frame, "error": "AgentTooLarge"})
    assert isinstance(known, AgentTooLarge) and known.details == {"bytes": 3}
    other = reader_process._error({**frame, "error": "SomethingElse", "code": "agent.other"})
    assert isinstance(other, StokesError) and other.code == "agent.other"


def test_an_artifact_too_large_to_send_is_refused_before_it_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from stokes_agent import extract

    monkeypatch.setattr(extract, "MAX_ARTIFACT_BYTES", 10)
    monkeypatch.setattr(extract, "extract_surfaces", lambda _dir: (b"x" * 11, {"patches": []}))
    with pytest.raises(AgentTooLarge):
        reads.surfaces(str(tmp_path))
    assert not list(tmp_path.iterdir())
