"""The client half of the resumable upload, against the agent's real store (ADR-0062, M5).

The "host" is a real `JobStore`; the wire is a function that calls it and can be told to drop the
connection or damage a chunk. What is pinned: a file arrives whole and verified, an upload that
is cut off carries on from what the host holds, damage is caught and re-sent, a refusal is not
retried, and an older agent falls back to `job.put`.
"""

from __future__ import annotations

import hashlib
import itertools
from pathlib import Path
from typing import Any

import pytest

from stokes.errors import ProtocolError
from stokes.run import staging, upload
from stokes_agent import jobs, uploads
from stokes_agent.client import AgentError
from stokes_agent.engine_env import EngineEnv
from stokes_agent.jobs import JobError, JobStore, Step

STL = "constant/geometry/part.stl"


def stl(triangles: int) -> bytes:
    facet = (
        "facet normal 0 0 1\n outer loop\n  vertex 0 0 0\n  vertex 1 0 0\n  vertex 0 1 0\n"
        " endloop\nendfacet\n"
    )
    return ("solid part\n" + facet * triangles + "endsolid part\n").encode()


class Wire:
    """`runner.call` onto a store, with faults a test switches on."""

    def __init__(self, store: JobStore, *, old_agent: bool = False) -> None:
        self.store = store
        self.old_agent = old_agent
        self.calls: list[str] = []
        self.chunks = 0
        self.sent = 0
        self.packs = True
        self.drop_at: set[int] = set()
        self.damage_at: set[int] = set()
        self.reconnects = 0
        self.connected = True

    def reconnect(self) -> None:
        self.reconnects += 1
        self.connected = True

    def __call__(self, method: str, timeout: float = 60.0, **params: Any) -> Any:
        if not self.connected:
            raise ProtocolError("connection lost: the tunnel is gone")
        self.calls.append(method)
        try:
            return self._dispatch(method, params)
        except JobError as exc:
            raise AgentError(exc.message, code=exc.code, details=exc.details) from exc

    def _dispatch(self, method: str, params: dict[str, Any]) -> Any:
        store = self.store
        if method.startswith("job.upload_") and self.old_agent:
            raise AgentError(f"unknown method {method!r}", code="agent.error")
        if method == "job.create":
            steps = [Step(item["name"], tuple(item["argv"])) for item in params["steps"]]
            return {"job": store.create(params["files"], steps)}
        if method == "job.upload_begin":
            begun = uploads.begin(
                store,
                params["job"],
                params["path"],
                params["size"],
                params["sha256"],
                params.get("restart", False),
            )
            if not self.packs:
                del begun["packed"]
            return begun
        if method == "job.upload_chunk":
            self.chunks += 1
            data = params["data"]
            if self.chunks in self.drop_at:
                # The chunk arrived and the reply did not: the worst place for a drop.
                uploads.chunk(
                    store,
                    params["job"],
                    params["path"],
                    params["offset"],
                    data,
                    params["sha256"],
                    params.get("packed", False),
                )
                self.connected = False
                raise ProtocolError("connection lost: reset by peer")
            if self.chunks in self.damage_at:
                data = bytes([data[0] ^ 0xFF]) + data[1:]
            self.sent += len(data)
            return uploads.chunk(
                store,
                params["job"],
                params["path"],
                params["offset"],
                data,
                params["sha256"],
                params.get("packed", False),
            )
        if method == "job.upload_end":
            return uploads.end(store, params["job"], params["path"])
        if method == "job.put":
            size = store.put(
                params["job"], params["path"], params["data"], params["offset"], params["final"]
            )
            return {"size": size}
        if method == "job.delete":
            return {"deleted": store.delete(params["job"])}
        if method == "agent.info":
            return {"limits": {"max_job_bytes": jobs.max_job_bytes()}}
        raise AssertionError(f"unexpected call {method}")


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> JobStore:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    program = bin_dir / "blockMesh"
    program.write_bytes(b"")
    made = EngineEnv(
        bashrc=str(tmp_path / "bashrc"),
        env={"PATH": str(bin_dir)},
        project="OpenFOAM",
        version="14",
        flavour="org",
        seconds=0.0,
        native_tools={"blockMesh": str(program)},
    )
    monkeypatch.setattr(jobs, "resolve_engine", lambda engine=None: made)
    monkeypatch.setattr(jobs, "_posix_host", lambda: True)
    monkeypatch.setattr(jobs, "NATIVE_WINDOWS", False)
    monkeypatch.setattr(upload, "CHUNK_BYTES", 700)
    return JobStore(tmp_path / "jobs")


def new_job(store: JobStore) -> str:
    return store.create({"system/controlDict": "x"}, [Step("mesh", ("blockMesh",))])


def test_a_file_arrives_whole_and_verified(store: JobStore) -> None:
    wire = Wire(store)
    job = new_job(store)
    data = stl(30)
    seen: list[int] = []
    done = upload.send_file(wire, job, STL, data, on_bytes=seen.append, pause=0)
    assert done == {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    assert (store.job_dir(job) / STL).read_bytes() == data
    assert sum(seen) == len(data) and wire.chunks == -(-len(data) // 700)


def test_a_dropped_connection_is_resumed_from_what_the_host_holds(store: JobStore) -> None:
    """The third chunk lands and its reply is lost. After reconnecting, the host says how much it
    holds, the prefix is checked by hash, and only the rest is sent."""
    wire = Wire(store)
    wire.drop_at = {3}
    job = new_job(store)
    data = stl(30)
    seen: list[int] = []
    upload.send_file(wire, job, STL, data, on_bytes=seen.append, reconnect=wire.reconnect, pause=0)
    assert (store.job_dir(job) / STL).read_bytes() == data
    assert wire.reconnects == 1
    assert wire.calls.count("job.upload_begin") == 2
    assert wire.chunks == -(-len(data) // 700), "a chunk the host already held was sent again"
    assert sum(seen) == len(data), "the progress counted bytes twice or lost some"


def test_a_chunk_damaged_on_the_way_is_caught_and_sent_again(store: JobStore) -> None:
    wire = Wire(store)
    wire.damage_at = {2}
    job = new_job(store)
    data = stl(30)
    upload.send_file(wire, job, STL, data, reconnect=wire.reconnect, pause=0)
    assert (store.job_dir(job) / STL).read_bytes() == data
    assert wire.reconnects == 0, "a bad hash is not a lost connection"


def test_chunks_go_packed_to_an_agent_that_can_take_them(store: JobStore) -> None:
    """The file, the progress and a resume after a drop are the same; the line carries less."""
    data = stl(300)
    whole: dict[bool, int] = {}
    for packs in (True, False):
        wire = Wire(store)
        wire.packs, wire.drop_at, wire.damage_at = packs, {3}, {5}
        job = new_job(store)
        seen: list[int] = []
        upload.send_file(
            wire, job, STL, data, on_bytes=seen.append, reconnect=wire.reconnect, pause=0, pack=True
        )
        assert (store.job_dir(job) / STL).read_bytes() == data
        assert sum(seen) == len(data)
        whole[packs] = wire.sent
    assert whole[True] < 0.3 * whole[False]


def test_a_chunk_that_packing_does_not_shrink_goes_as_it_is(store: JobStore) -> None:
    wire = Wire(store)
    job = new_job(store)
    data = b"".join(hashlib.sha256(str(i).encode()).digest() for i in range(20))
    with pytest.raises(AgentError):  # not an STL, which the lint says once the file is whole
        upload.send_file(wire, job, STL, data, pause=0, pack=True)
    assert wire.sent == len(data)


def test_a_part_on_the_host_that_is_not_this_files_start_is_thrown_away(store: JobStore) -> None:
    job = new_job(store)
    data = stl(30)
    digest = hashlib.sha256(data).hexdigest()
    uploads.begin(store, job, STL, len(data), digest)
    wrong = b"x" * 300
    uploads.chunk(store, job, STL, 0, wrong, hashlib.sha256(wrong).hexdigest())
    seen: list[int] = []
    upload.send_file(Wire(store), job, STL, data, on_bytes=seen.append, pause=0)
    assert (store.job_dir(job) / STL).read_bytes() == data
    assert sum(seen) == len(data)


def test_retries_are_bounded_and_a_refusal_is_not_retried(
    store: JobStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = new_job(store)
    data = stl(30)
    gone = Wire(store)
    gone.connected = False
    with pytest.raises(ProtocolError):
        upload.send_file(gone, job, STL, data, retries=2, pause=0)
    monkeypatch.setattr(jobs, "max_file_bytes", lambda: 100)
    refused = Wire(store)
    with pytest.raises(AgentError) as caught:
        upload.send_file(refused, job, STL, data, pause=0)
    assert caught.value.code == "agent.too_large"
    assert refused.calls == ["job.upload_begin"], "a refusal was asked again"


def test_a_cancel_between_chunks_stops_the_upload(store: JobStore) -> None:
    wire = Wire(store)
    job = new_job(store)

    def stop() -> None:
        if wire.chunks >= 2:
            raise staging.StagingCancelled("staging was cancelled")

    with pytest.raises(staging.StagingCancelled):
        upload.send_file(wire, job, STL, stl(30), cancelled=stop, pause=0)
    assert wire.chunks == 2


def test_an_older_agent_says_so_once(store: JobStore) -> None:
    wire = Wire(store, old_agent=True)
    with pytest.raises(upload.UploadUnsupported):
        upload.send_file(wire, new_job(store), STL, stl(30), pause=0)
    assert wire.calls == ["job.upload_begin"]


# ------------------------------------------------------------------ through staging.stage


def big_case(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    monkeypatch.setattr(staging, "INLINE_LIMIT_BYTES", 500)
    monkeypatch.setattr(staging, "CHUNK_BYTES", 700)
    return {"system/controlDict": "x", STL: stl(30).decode()}


def test_stage_uses_the_hashed_upload_and_survives_a_drop(
    store: JobStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = big_case(monkeypatch)
    monkeypatch.setattr(upload, "PAUSE_S", 0)
    wire = Wire(store)
    wire.drop_at = {2}
    progress: list[tuple[int, int]] = []
    created = staging.stage(
        wire,
        files,
        steps=[{"name": "mesh", "argv": ["blockMesh"]}],
        on_bytes=lambda sent, total: progress.append((sent, total)),
        reconnect=wire.reconnect,
    )
    job = created["job"]
    assert (store.job_dir(job) / STL).read_bytes() == files[STL].encode()
    assert "job.put" not in wire.calls and "job.delete" not in wire.calls
    total = sum(len(str(value).encode()) for value in files.values())
    assert progress[-1] == (total, total)
    assert all(a[0] <= b[0] for a, b in itertools.pairwise(progress))


def test_stage_falls_back_to_job_put_on_an_older_agent(
    store: JobStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = big_case(monkeypatch)
    wire = Wire(store, old_agent=True)
    created = staging.stage(wire, files, steps=[{"name": "mesh", "argv": ["blockMesh"]}])
    assert (store.job_dir(created["job"]) / STL).read_bytes() == files[STL].encode()
    assert wire.calls.count("job.upload_begin") == 1, "the old agent was asked more than once"
    assert "job.put" in wire.calls


def test_stage_asks_for_the_job_to_be_removed_when_the_upload_cannot_be_finished(
    store: JobStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The refusal is what the caller gets, and the clean-up is attempted as it is for `job.put`.
    (The agent refuses to delete a job that is still `queued`, so the folder stays: that is the
    agent's existing rule, and `stage` logs it rather than hiding the refusal that mattered.)"""
    files = big_case(monkeypatch)
    monkeypatch.setattr(jobs, "max_file_bytes", lambda: 100)
    wire = Wire(store)
    with pytest.raises(AgentError) as caught:
        staging.stage(wire, files, steps=[{"name": "mesh", "argv": ["blockMesh"]}])
    assert caught.value.code == "agent.too_large"
    assert wire.calls[-1] == "job.delete"


# ------------------------------------------------------------------ the host's limit


def test_the_hosts_own_job_limit_is_read_and_never_guessed_upward(
    store: JobStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(jobs.MAX_JOB_BYTES_ENV, str(6 * 1024**3))
    assert upload.host_job_limit(Wire(store)) == 6 * 1024**3

    def no_limits(method: str, **params: Any) -> Any:
        return {"agent": "stokes-agent/0.0.1"}

    def broken(method: str, **params: Any) -> Any:
        raise ProtocolError("connection lost")

    def odd(method: str, **params: Any) -> Any:
        return {"limits": {"max_job_bytes": "lots"}}

    for call in (no_limits, broken, odd):
        assert upload.host_job_limit(call) == upload.DEFAULT_JOB_BYTES == 1024**3
