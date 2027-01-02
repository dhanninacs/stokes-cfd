"""Resumable uploads, the host's own limits, the per-GPU lock and the usage ledger (ADR-0062,
M5 and M7), on the agent's side.

No process is started and no card is needed: the launch boundary is a stand-in that records the
environment it was given, and the cards are whatever a test says the probe found.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import threading
import time
import zlib
from pathlib import Path
from typing import Any

import pytest

from stokes_agent import gpu_lock, jobs, uploads, usage
from stokes_agent.client import AgentClient, AgentError
from stokes_agent.engine_env import EngineEnv
from stokes_agent.jobs import JobBadParams, JobError, JobGpuBusy, JobStore, JobTooLarge, Step
from stokes_agent.server import AgentServer

STL = "constant/geometry/part.stl"
CARDS = [{"name": "Card A", "memory_bytes": 1}, {"name": "Card B", "memory_bytes": 1}]


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def stl(triangles: int) -> bytes:
    """An ASCII STL: the one large text file the linter lets a client stage."""
    facet = (
        "facet normal 0 0 1\n outer loop\n  vertex 0 0 0\n  vertex 1 0 0\n  vertex 0 1 0\n"
        " endloop\nendfacet\n"
    )
    return ("solid part\n" + facet * triangles + "endsolid part\n").encode()


class Process:
    """A stand-in process that runs until it is told to end."""

    launched: list[Process] = []

    def __init__(self, argv: list[str], env: dict[str, str]) -> None:
        self.pid = 4242 + len(Process.launched)
        self.argv = argv
        self.env = dict(env)
        self.returncode: int | None = None
        self.done = threading.Event()
        Process.launched.append(self)

    def poll(self) -> int | None:
        if self.done.is_set():
            self.returncode = 0
        return self.returncode

    def wait(self, timeout: float | None = None) -> int:
        self.done.wait(timeout)
        return 0

    def finish(self) -> None:
        self.done.set()


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> JobStore:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    tools: dict[str, str] = {}
    for name in ("blockMesh", "gpuSimpleFoam", "gpuVoFFoam"):
        program = bin_dir / name
        program.write_bytes(b"")
        program.chmod(0o755)
        tools[name] = str(program)
    made = EngineEnv(
        bashrc=str(tmp_path / "bashrc"),
        env={"PATH": str(bin_dir)},
        project="OpenFOAM",
        version="14",
        flavour="org",
        seconds=0.0,
        native_tools=tools,
    )
    Process.launched = []
    monkeypatch.setattr(jobs, "resolve_engine", lambda engine=None: made)
    monkeypatch.setattr(jobs, "_posix_host", lambda: True)
    monkeypatch.setattr(jobs, "_getpgid", lambda pid: pid)
    monkeypatch.setattr(jobs, "_native_case", lambda name, argv, cwd: (argv, cwd))
    monkeypatch.setattr(jobs, "_launch", lambda argv, cwd, env, output: Process(argv, env))
    monkeypatch.setattr(jobs, "NATIVE_WINDOWS", False)
    monkeypatch.delenv(gpu_lock.VISIBLE, raising=False)
    monkeypatch.delenv(gpu_lock.SWITCH, raising=False)
    made_store = JobStore(tmp_path / "jobs")
    made_store.gpus = lambda: list(CARDS)
    return made_store


def new_job(store: JobStore, program: str = "blockMesh") -> str:
    return store.create({"system/controlDict": "x"}, [Step("solve", (program,))])


def wait_for(condition: Any, what: str, timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.01)
    raise AssertionError(f"timed out waiting for {what}")


def settle(store: JobStore, job: str) -> dict[str, Any]:
    wait_for(lambda: store.status(job)["state"] not in ("queued", "running"), f"{job} to end")
    return dict(store.status(job))


# ------------------------------------------------------------------ uploads


def test_a_file_goes_up_in_hashed_chunks_and_is_named_only_when_whole(store: JobStore) -> None:
    job = new_job(store)
    data = stl(40)
    half = len(data) // 2
    first = uploads.begin(store, job, STL, len(data), sha(data))
    assert first["offset"] == 0 and first["sha256_so_far"] == sha(b"")
    assert uploads.chunk(store, job, STL, 0, data[:half], sha(data[:half]))["offset"] == half
    target = store.job_dir(job) / STL
    assert not target.exists(), "the file has its name before it is whole"
    uploads.chunk(store, job, STL, half, data[half:], sha(data[half:]))
    done = uploads.end(store, job, STL)
    assert done == {"size": len(data), "sha256": sha(data)}
    assert target.read_bytes() == data
    assert not target.with_name(target.name + ".part").exists()
    assert store.status(job).get("uploads") == {}, "a finished upload stays declared"


def test_an_upload_resumes_from_what_the_host_holds_after_a_dropped_connection(
    store: JobStore,
) -> None:
    """The client forgets everything; the host says how much it has and the hash of that much."""
    job = new_job(store)
    data = stl(40)
    cut = 1000
    uploads.begin(store, job, STL, len(data), sha(data))
    uploads.chunk(store, job, STL, 0, data[:cut], sha(data[:cut]))
    again = uploads.begin(store, job, STL, len(data), sha(data))
    assert again["offset"] == cut
    assert again["sha256_so_far"] == sha(data[:cut]), "the client checks its own prefix by this"
    uploads.chunk(store, job, STL, cut, data[cut:], sha(data[cut:]))
    assert uploads.end(store, job, STL)["sha256"] == sha(data)


def test_a_different_file_under_the_same_name_or_a_restart_begins_again(store: JobStore) -> None:
    job = new_job(store)
    data, other = stl(40), stl(41)
    uploads.begin(store, job, STL, len(data), sha(data))
    uploads.chunk(store, job, STL, 0, data[:500], sha(data[:500]))
    assert uploads.begin(store, job, STL, len(other), sha(other))["offset"] == 0
    uploads.chunk(store, job, STL, 0, other[:500], sha(other[:500]))
    assert uploads.begin(store, job, STL, len(other), sha(other), restart=True)["offset"] == 0


def test_a_chunk_whose_hash_is_wrong_writes_nothing(store: JobStore) -> None:
    job = new_job(store)
    data = stl(40)
    uploads.begin(store, job, STL, len(data), sha(data))
    with pytest.raises(uploads.UploadHashMismatch) as refused:
        uploads.chunk(store, job, STL, 0, data[:500], sha(b"something else"))
    assert refused.value.code == "agent.bad_hash"
    assert uploads.begin(store, job, STL, len(data), sha(data))["offset"] == 0


def test_a_packed_chunk_is_held_to_the_size_of_a_plain_one(
    store: JobStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What comes out of a packed chunk is bounded, and it must be one whole stream."""
    monkeypatch.setattr(jobs, "MAX_UPLOAD_CHUNK_BYTES", 1000)
    job = new_job(store)
    data = stl(5)
    uploads.begin(store, job, STL, 5000, sha(data))
    good = zlib.compress(data)
    for bad in (zlib.compress(b"0" * 1_000_000), good[:-3], good + b"more", data):
        with pytest.raises(JobError):
            uploads.chunk(store, job, STL, 0, bad, sha(bad), packed=True)
    with pytest.raises(JobError):  # the hash is of what was sent
        uploads.chunk(store, job, STL, 0, good, sha(data), packed=True)
    assert not (store.job_dir(job) / (STL + ".part")).exists()
    held = uploads.chunk(store, job, STL, 0, good, sha(good), packed=True)["offset"]
    assert held == len(data) > len(good)


def test_a_chunk_at_the_wrong_offset_or_past_the_declared_size_is_refused(store: JobStore) -> None:
    job = new_job(store)
    data = stl(40)
    uploads.begin(store, job, STL, 600, sha(data[:600]))
    with pytest.raises(JobBadParams, match="does not match the 0 bytes"):
        uploads.chunk(store, job, STL, 100, data[:100], sha(data[:100]))
    with pytest.raises(JobBadParams, match="declared as 600"):
        uploads.chunk(store, job, STL, 0, data[:700], sha(data[:700]))
    with pytest.raises(JobBadParams, match="no upload open"):
        uploads.chunk(store, job, "constant/geometry/other.stl", 0, b"x", sha(b"x"))


def test_a_whole_file_with_the_wrong_hash_is_discarded_not_named(store: JobStore) -> None:
    """Every chunk was honest about itself, and the file is still not the one declared."""
    job = new_job(store)
    data = stl(40)
    uploads.begin(store, job, STL, len(data), sha(b"a different file of the same size"))
    uploads.chunk(store, job, STL, 0, data, sha(data))
    with pytest.raises(uploads.UploadHashMismatch, match="discarded"):
        uploads.end(store, job, STL)
    target = store.job_dir(job) / STL
    assert not target.exists() and not target.with_name(target.name + ".part").exists()


def test_ending_early_says_how_much_is_missing(store: JobStore) -> None:
    job = new_job(store)
    data = stl(40)
    uploads.begin(store, job, STL, len(data), sha(data))
    uploads.chunk(store, job, STL, 0, data[:100], sha(data[:100]))
    with pytest.raises(JobBadParams, match="holds 100 of its"):
        uploads.end(store, job, STL)


def test_the_same_path_rules_as_job_put_apply(store: JobStore) -> None:
    job = new_job(store)
    for bad in ("../escape.stl", "/etc/passwd", "state.json", "constant/x.part"):
        with pytest.raises(jobs.JobError):
            uploads.begin(store, job, bad, 1, sha(b"x"))
    with pytest.raises(JobBadParams, match="sha256"):
        uploads.begin(store, job, STL, 1, "not-a-hash")


def test_a_finished_upload_is_linted_like_any_staged_file(store: JobStore) -> None:
    job = new_job(store)
    data = b"\x00\x01\x02 not a dictionary and not text"
    path = "system/fvSchemes"
    uploads.begin(store, job, path, len(data), sha(data))
    uploads.chunk(store, job, path, 0, data, sha(data))
    with pytest.raises(jobs.JobError):
        uploads.end(store, job, path)


def test_files_are_not_accepted_once_the_job_has_started(store: JobStore) -> None:
    job = new_job(store)
    store.start(job)
    with pytest.raises(JobBadParams, match="only while it is queued"):
        uploads.begin(store, job, STL, 1, sha(b"x"))
    wait_for(lambda: len(Process.launched) == 1, "the step to launch")
    Process.launched[0].finish()
    settle(store, job)


# ------------------------------------------------------------------ the host's own limits


def test_the_job_limit_counts_what_was_declared_before_a_byte_arrives(
    store: JobStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(jobs, "max_job_bytes", lambda: 5000)
    job = new_job(store)
    uploads.begin(store, job, STL, 3000, sha(b"a"))
    with pytest.raises(JobTooLarge) as refused:
        uploads.begin(store, job, "constant/geometry/second.stl", 3000, sha(b"b"))
    assert refused.value.details["limit"] == 5000
    assert not (store.job_dir(job) / "constant/geometry/second.stl.part").exists()


def test_the_host_owner_raises_the_limits_and_a_client_cannot(
    store: JobStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Past the default cap by the owner's setting; the default stands when it is unset or odd."""
    monkeypatch.setattr(jobs, "_free_bytes", lambda path: 2 * 1024**3)
    assert jobs.max_job_bytes() == jobs.MAX_JOB_BYTES == 1024**3
    assert jobs.max_file_bytes() == jobs.MAX_FILE_BYTES == 512 * 1024**2
    job = new_job(store)
    with pytest.raises(JobTooLarge):
        uploads.begin(store, job, STL, 600 * 1024**2, sha(b"big"))
    monkeypatch.setenv(jobs.MAX_FILE_BYTES_ENV, str(2 * 1024**3))
    monkeypatch.setenv(jobs.MAX_JOB_BYTES_ENV, str(8 * 1024**3))
    monkeypatch.setattr(jobs, "_free_bytes", lambda path: 64 * 1024**3)
    assert jobs.max_job_bytes() == 8 * 1024**3
    assert uploads.begin(store, job, STL, 600 * 1024**2, sha(b"big"))["offset"] == 0
    uploads.begin(store, job, "constant/geometry/b.stl", 600 * 1024**2, sha(b"big2"))
    for odd in ("", "lots", "-5", "12", str(1024**5)):
        monkeypatch.setenv(jobs.MAX_JOB_BYTES_ENV, odd)
        assert jobs.max_job_bytes() == (64 * 1024**3 - jobs.DISK_RESERVE_BYTES) // 2, odd


def test_an_unset_limit_is_half_of_the_room_on_the_disk(monkeypatch: pytest.MonkeyPatch) -> None:
    gib = 1024**3
    for free, job, file in ((0, 1, 0.5), (41, 20, 10), (9000, 64, 32)):
        monkeypatch.setattr(jobs, "_free_bytes", lambda path, free=free: free * gib)
        assert jobs.max_job_bytes() == job * gib
        assert jobs.max_file_bytes() == file * gib
        assert jobs.max_copy_bytes() == max(job, 2) * gib
    monkeypatch.setenv(jobs.MAX_JOB_BYTES_ENV, str(3 * gib))
    assert jobs.max_job_bytes() == jobs.max_copy_bytes() == 3 * gib, "the owner can lower it too"


def test_a_copy_is_held_to_the_limit_and_to_the_reserve(
    store: JobStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(jobs, "max_copy_bytes", lambda: 5000)
    with pytest.raises(JobTooLarge):
        store._check_copy_room(5001, 1)
    monkeypatch.setattr(jobs, "_free_bytes", lambda path: jobs.DISK_RESERVE_BYTES + 100)
    store._check_copy_room(5000, 100)
    with pytest.raises(jobs.JobNoSpace):
        store._check_copy_room(5000, 101)


def test_the_disk_reserve_is_kept(store: JobStore, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(jobs, "_free_bytes", lambda path: jobs.DISK_RESERVE_BYTES + 100)
    job = new_job(store)
    with pytest.raises(jobs.JobNoSpace):
        uploads.begin(store, job, STL, 5000, sha(b"a"))


# ------------------------------------------------------------------ over the wire


def test_the_upload_methods_and_limits_over_the_protocol(
    store: JobStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(jobs.MAX_JOB_BYTES_ENV, str(4 * 1024**3))
    monkeypatch.setenv(jobs.MAX_FILE_BYTES_ENV, str(512 * 1024**2))

    async def scenario() -> None:
        server = AgentServer(jobs=store)
        host, port = await server.start()
        client = await AgentClient.connect(host, port, server.token)
        try:
            info = await client.call("agent.info")
            assert info["limits"] == {
                "max_job_bytes": 4 * 1024**3,
                "max_file_bytes": 512 * 1024**2,
                "max_chunk_bytes": 8 * 1024**2,
            }
            for method in ("job.upload_begin", "job.upload_chunk", "job.upload_end", "host.usage"):
                assert method in info["methods"]
            job = (
                await client.call(
                    "job.create",
                    files={"system/controlDict": "x"},
                    steps=[{"name": "solve", "argv": ["blockMesh"]}],
                )
            )["job"]
            data = stl(30)
            begun = await client.call(
                "job.upload_begin", job=job, path=STL, size=len(data), sha256=sha(data)
            )
            assert begun["offset"] == 0 and begun["chunk"] == 8 * 1024**2
            with pytest.raises(AgentError) as bad:
                await client.call(
                    "job.upload_chunk", job=job, path=STL, offset=0, data=data, sha256=sha(b"x")
                )
            assert bad.value.code == "agent.bad_hash"
            assert begun["packed"] is True
            small = zlib.compress(data)
            await client.call(
                "job.upload_chunk",
                job=job,
                path=STL,
                offset=0,
                data=small,
                sha256=sha(small),
                packed=True,
            )
            ended = await client.call("job.upload_end", job=job, path=STL)
            assert ended["sha256"] == sha(data)
        finally:
            await client.close()
            await server.stop()

    asyncio.run(scenario())


# ------------------------------------------------------------------ one job per GPU


def test_a_gpu_job_is_given_one_card_and_its_status_says_which(store: JobStore) -> None:
    job = new_job(store, "gpuSimpleFoam")
    store.start(job)
    wait_for(lambda: len(Process.launched) == 1, "the step to launch")
    assert Process.launched[0].env["CUDA_VISIBLE_DEVICES"] == "0"
    status = store.status(job)
    assert status["gpu"]["device"] == "0" and status["gpu"]["name"] == "Card A"
    lock = gpu_lock.read(gpu_lock.lock_dir(store.root), "0")
    assert lock is not None and lock["job"] == job and lock["pid"] == os.getpid()
    Process.launched[0].finish()
    assert settle(store, job)["state"] == "done"
    assert gpu_lock.read(gpu_lock.lock_dir(store.root), "0") is None, "the card was not given back"


def test_a_second_gpu_job_gets_the_other_card_and_a_third_is_refused_and_stays_queued(
    store: JobStore,
) -> None:
    first, second, third = (new_job(store, "gpuSimpleFoam") for _ in range(3))
    store.start(first)
    store.start(second)
    wait_for(lambda: len(Process.launched) == 2, "both steps to launch")
    assert sorted(p.env["CUDA_VISIBLE_DEVICES"] for p in Process.launched) == ["0", "1"]
    with pytest.raises(JobGpuBusy) as refused:
        store.start(third)
    assert refused.value.code == "agent.gpu_busy"
    assert first in str(refused.value) and second in str(refused.value)
    assert store.status(third)["state"] == "queued", "a refused job must stay startable"
    assert len(Process.launched) == 2, "the refused job launched something"
    # The first job has the first card, but its thread may launch after the second job's
    next(p for p in Process.launched if p.env["CUDA_VISIBLE_DEVICES"] == "0").finish()
    settle(store, first)
    store.start(third)
    wait_for(lambda: len(Process.launched) == 3, "the third to launch")
    assert Process.launched[2].env["CUDA_VISIBLE_DEVICES"] == "0"
    for process in Process.launched:
        process.finish()
    settle(store, second)
    settle(store, third)


def test_a_job_that_needs_no_gpu_takes_no_card_and_gets_no_variable(store: JobStore) -> None:
    job = new_job(store, "blockMesh")
    store.start(job)
    wait_for(lambda: len(Process.launched) == 1, "the step to launch")
    assert "CUDA_VISIBLE_DEVICES" not in Process.launched[0].env
    assert "gpu" not in store.status(job)
    Process.launched[0].finish()
    settle(store, job)


def test_the_experimental_gpu_programs_are_locked_too(store: JobStore) -> None:
    job = new_job(store, "gpuVoFFoam")
    store.start(job)
    wait_for(lambda: len(Process.launched) == 1, "the step to launch")
    assert Process.launched[0].env["CUDA_VISIBLE_DEVICES"] == "0"
    Process.launched[0].finish()
    settle(store, job)


def test_a_lock_left_by_an_agent_that_is_gone_is_nobodys(store: JobStore) -> None:
    """The restart case: the file is there, the process that wrote it is not."""
    folder = gpu_lock.lock_dir(store.root)
    folder.mkdir(parents=True)
    dead = {"device": "0", "pid": 2**22 + 12345, "start_ticks": 1, "job": "j_000000000000"}
    (folder / "gpu0.lock").write_text(json.dumps(dead))
    (folder / "gpu1.lock").write_text("cut short by a cra")
    job = new_job(store, "gpuSimpleFoam")
    store.start(job)
    wait_for(lambda: len(Process.launched) == 1, "the step to launch")
    assert Process.launched[0].env["CUDA_VISIBLE_DEVICES"] == "0"
    Process.launched[0].finish()
    settle(store, job)


def test_a_lock_held_by_another_live_agent_is_respected(
    store: JobStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two agents on one machine: the other one's card is not ours to take."""
    folder = gpu_lock.lock_dir(store.root)
    folder.mkdir(parents=True)
    other = {"device": "0", "pid": 999_001, "start_ticks": 7, "job": "j_aaaaaaaaaaaa"}
    (folder / "gpu0.lock").write_text(json.dumps(other))
    monkeypatch.setattr(gpu_lock, "holder_alive", lambda lock: True)
    job = new_job(store, "gpuSimpleFoam")
    store.start(job)
    wait_for(lambda: len(Process.launched) == 1, "the step to launch")
    assert Process.launched[0].env["CUDA_VISIBLE_DEVICES"] == "1"
    Process.launched[0].finish()
    settle(store, job)
    assert json.loads((folder / "gpu0.lock").read_text()) == other, "another agent's lock changed"


def test_a_reused_pid_is_not_mistaken_for_the_holder(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("stokes_agent.daemon.process_alive", lambda pid: True)
    monkeypatch.setattr(jobs, "_proc_start_ticks", lambda pid: 500)
    assert gpu_lock.holder_alive({"pid": 10, "start_ticks": 500}) is True
    assert gpu_lock.holder_alive({"pid": 10, "start_ticks": 499}) is False
    assert gpu_lock.holder_alive({"pid": 10, "start_ticks": None}) is True


def test_the_owner_limits_the_cards_or_switches_the_lock_off(
    store: JobStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(gpu_lock.VISIBLE, "1")
    assert gpu_lock.devices(CARDS) == ["1"]
    first = new_job(store, "gpuSimpleFoam")
    store.start(first)
    wait_for(lambda: len(Process.launched) == 1, "the step to launch")
    assert Process.launched[0].env["CUDA_VISIBLE_DEVICES"] == "1"
    with pytest.raises(JobGpuBusy):
        store.start(new_job(store, "gpuSimpleFoam"))
    monkeypatch.setenv(gpu_lock.SWITCH, "0")
    unlocked = new_job(store, "gpuSimpleFoam")
    store.start(unlocked)
    wait_for(lambda: len(Process.launched) == 2, "the unlocked job to launch")
    assert "CUDA_VISIBLE_DEVICES" not in Process.launched[1].env
    for process in Process.launched:
        process.finish()
    settle(store, first)
    settle(store, unlocked)
    # A limit written as UUIDs cannot be matched to the probe's list: no lock, not a wrong one.
    monkeypatch.setenv(gpu_lock.VISIBLE, "GPU-3f2a")
    assert gpu_lock.devices(CARDS) == []


def test_a_host_with_no_card_found_is_left_as_it_was(store: JobStore) -> None:
    store.gpus = list
    job = new_job(store, "gpuSimpleFoam")
    store.start(job)
    wait_for(lambda: len(Process.launched) == 1, "the step to launch")
    assert "CUDA_VISIBLE_DEVICES" not in Process.launched[0].env
    assert not gpu_lock.lock_dir(store.root).exists()
    Process.launched[0].finish()
    settle(store, job)


def test_gpu_busy_keeps_its_code_over_the_wire(store: JobStore) -> None:
    store.gpus = lambda: CARDS[:1]
    started: list[str] = []

    async def scenario() -> None:
        server = AgentServer(jobs=store)
        host, port = await server.start()
        client = await AgentClient.connect(host, port, server.token)
        try:
            step = [{"name": "solve", "argv": ["gpuSimpleFoam"]}]
            ids = [
                (await client.call("job.create", files={"system/controlDict": "x"}, steps=step))[
                    "job"
                ]
                for _ in range(2)
            ]
            await client.call("job.start", job=ids[0])
            started.append(ids[0])
            with pytest.raises(AgentError) as busy:
                await client.call("job.start", job=ids[1])
            assert busy.value.code == "agent.gpu_busy"
            status = await client.call("job.status", job=ids[0])
            assert status["gpu"]["device"] == "0"
            usage_now = await client.call("host.usage")
            assert [held["job"] for held in usage_now["gpus_held"]] == [ids[0]]
        finally:
            await client.close()
            await server.stop()

    asyncio.run(scenario())
    wait_for(lambda: len(Process.launched) == 1, "the step to launch")
    Process.launched[0].finish()
    settle(store, started[0])


# ------------------------------------------------------------------ usage


def test_a_finished_job_is_in_the_ledger_and_survives_its_deletion(store: JobStore) -> None:
    job = new_job(store, "gpuSimpleFoam")
    store.start(job)
    wait_for(lambda: len(Process.launched) == 1, "the step to launch")
    time.sleep(0.05)
    Process.launched[0].finish()
    settle(store, job)
    store.delete(job)
    found = usage.summary(store.root)
    assert found["jobs_counted"] == 1 and found["states"] == {"done": 1}
    line = found["jobs"][0]
    assert line["job"] == job and line["gpu"] == {"device": "0", "name": "Card A"}
    assert line["steps"][0]["program"] == "gpuSimpleFoam"
    assert line["wall_seconds"] > 0 and line["gpu_seconds"] == line["wall_seconds"]
    assert found["gpu_seconds"] == line["gpu_seconds"]
    assert found["gpus"][0]["device"] == "0" and found["gpus"][0]["jobs"] == 1
    assert found["programs"]["gpuSimpleFoam"]["steps"] == 1
    # Nothing of the case is in it: no file names, no paths.
    text = usage.ledger_path(store.root).read_text()
    assert "controlDict" not in text and str(store.root) not in text


def test_usage_adds_up_and_filters_by_when_a_job_ended(tmp_path: Path) -> None:
    root = tmp_path / "jobs"
    root.mkdir()

    def job(ident: str, start: str, end: str, gpu: bool) -> dict[str, Any]:
        return {
            "id": ident,
            "label": "duct",
            "state": "done",
            "ended": end,
            "gpu": {"device": "1", "name": "Card B"} if gpu else None,
            "steps": [
                {"name": "mesh", "argv": ["blockMesh"], "started": start, "ended": start},
                {
                    "name": "solve",
                    "argv": ["foamRun", "-solver", "x"],
                    "started": start,
                    "ended": end,
                },
            ],
        }

    usage.record(root, job("j_1", "2026-12-01T10:00:00+00:00", "2026-12-01T11:00:00+00:00", True))
    usage.record(root, job("j_2", "2026-12-10T10:00:00+00:00", "2026-12-10T10:30:00+00:00", False))
    usage.ledger_path(root).open("a").write("this line is not JSON\n")
    everything = usage.summary(root)
    assert everything["jobs_counted"] == 2
    assert everything["wall_hours"] == 1.5 and everything["gpu_hours"] == 1.0
    assert everything["programs"]["foamRun"] == {"seconds": 5400.0, "steps": 2}
    from datetime import datetime

    later = usage.summary(
        root, since=datetime.fromisoformat("2026-12-05T00:00:00+00:00").timestamp()
    )
    assert later["jobs_counted"] == 1 and later["gpu_hours"] == 0.0
    assert [line["job"] for line in later["jobs"]] == ["j_2"]


def test_an_unwritable_ledger_does_not_fail_the_job(
    store: JobStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(usage, "ledger_path", lambda root: root / "no" / "\0bad" / "x")
    job = new_job(store)
    store.start(job)
    wait_for(lambda: len(Process.launched) == 1, "the step to launch")
    Process.launched[0].finish()
    assert settle(store, job)["state"] == "done"


def test_a_record_open_elsewhere_is_waited_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows refuses the rename while a virus scanner has the record open: a finished job must
    not end as failed for that."""
    waited: list[float] = []
    monkeypatch.setattr(jobs.time, "sleep", waited.append)
    refused = [PermissionError("open elsewhere")] * 6
    plain = Path.replace

    def busy(self: Path, target: Path) -> Path:
        if refused:
            raise refused.pop()
        return plain(self, target)

    monkeypatch.setattr(Path, "replace", busy)
    folder = tmp_path / "jobs" / "j_0123456789ab"
    folder.mkdir(parents=True)
    jobs.write_state(folder, {"state": "done"})
    assert jobs.read_record(jobs.record_file(folder)) == {"state": "done"}
    assert len(waited) == 6 and sum(waited) > 0.5

    refused = [PermissionError("held for good")] * 50
    with pytest.raises(PermissionError, match="held for good"):
        jobs.write_state(folder, {"state": "failed"})
