"""How a run reaches a host: create the job, listen to it, finish it (ADR-0023, T-214b).

`FoamRunExecutor` is the one executor the skeleton has. It writes the case, stages it beside
the mesh
result, starts `foamRun`, and turns the agent's events into `run.*` ones.

## The listener does no work

`_on_event` is called on the **runner's event thread**, so it maps and forwards and returns.
Reading the
agent's files is a round trip, so it happens on a worker thread once the job is over — a
listener that
blocked would stall the reader for every other job on the host.

## The file is the authority, the events are the live view

The agent rate-limits its events, so a fast run's history **on the wire** is incomplete by
design. Once the
job is over this reads `monitors/residuals.jsonl` back — which has every block — and replaces
the in-memory
history with it. That is what makes a finished run's chart show the whole run.

## What a monitor file is worth, and what it is not

The controlDict's function objects write `postProcessing/<function>/<time>/<file>`, and the
last value in
each is what a user wants to see. **[VERIFY-OF14]**: the paths below were measured from
T-212's duct run,
not assumed. A file that is absent is absent from `monitors` rather than defaulted to zero — a
flow rate of
0 and no flow rate at all are different, and only one of them is true.
"""

from __future__ import annotations

import contextlib
import threading
from typing import TYPE_CHECKING, Any

from stokes.compile.coupled import simple as coupled_writer
from stokes.compile.foam import Dict, Entry, Raw, render_file
from stokes.compile.of14 import adjoint as adjoint_writer
from stokes.compile.of14 import fluid as fluid_writer
from stokes.compile.of14 import radiation as radiation_writer
from stokes.compile.of14 import species as species_writer
from stokes.compile.of14 import steps as solve_steps
from stokes.compile.of14 import viscosity as viscosity_writer
from stokes.compile.of14 import vof as free_surface_writer
from stokes.compile.of14 import write as solve_write
from stokes.compile.of14 import zones as zone_writer
from stokes.compile.time_limits import for_cells
from stokes.compile.two_phase import ENGINES as FREE_SURFACE_ENGINES
from stokes.log import fields, get_logger
from stokes.run import staging
from stokes.run.errors import SolveInvalid
from stokes.run.monitors import fluid_constants, monitor_records
from stokes.run.phase_volume import fluid_names
from stokes.run.records import FINAL_STATES

if TYPE_CHECKING:  # pragma: no cover - typing only
    from collections.abc import Callable

    from stokes.api.session import Session
    from stokes.compile.snapshot import SolveSnapshot
    from stokes.run.records import RunRecord

log = get_logger(__name__)

#: The name this executor answers to, and the kind of run it makes (ADR-0023).
NAME = "of14.incompressibleFluid"
KINDS = ("simulation",)

#: Where the parser writes every block (T-213). Read back once the job ends.
HISTORY_FILE = "monitors/residuals.jsonl"

#: The function-object output a run leaves, and the key each becomes in `monitors`.
#:
#: **[VERIFY-OF14], measured on T-212's duct run.** `patchFlowRate` writes
# : `postProcessing/<name>/<time>/surfaceFieldValue.dat` with a `# Time` header and one row
# per write;
#: `patchAverage` writes the same shape for `p`. The directory name carries the function's ARGUMENTS
#: (`patchFlowRate(patch=inlet)`), so the patch is read from the file's own header line rather than
#: parsed out of the path.
MONITOR_FILES: tuple[tuple[str, str, str], ...] = (
    ("flow_rate", "patchFlowRate", "surfaceFieldValue.dat"),
    ("p_mean", "patchAverage", "surfaceFieldValue.dat"),
)

# : The most monitor files to read, and the most lines to take from each. A run writes one per
# patch per
#: function, and the last value is what is wanted.
MAX_MONITOR_FILES = 32
MAX_MONITOR_BYTES = 256 * 1024
#: The most of the residual history read back, in `job.read`'s 1 MiB pieces; `MAX_HISTORY` blocks
#: of a reacting run are about 50 MB.
MAX_HISTORY_BYTES = 64 * 1024 * 1024
HISTORY_PIECE_BYTES = 1024 * 1024
#: The most of one monitor's file read for its history: the agent's own cap for one `job.read`.
MAX_SERIES_BYTES = 1024 * 1024


def read_tail(runner: Any, job: str, path: str, max_bytes: int) -> str | None:
    """The last ``max_bytes`` of a job file as whole lines, or None when it cannot be read.

    An agent older than `job.read`'s ``offset`` refuses it; its start is read instead, less a
    last line the cap cut (a value cut mid-number reads as another number: 2.9 for 2.93e+02).
    """
    try:
        reply = runner.call(
            "job.read", job=job, path=path, max_bytes=max_bytes, offset=-max_bytes, timeout=60.0
        )
    except Exception:
        log.debug("tail of %s not readable by offset; reading its start", path, exc_info=True)
        try:
            reply = runner.call("job.read", job=job, path=path, max_bytes=max_bytes, timeout=60.0)
        except Exception:
            log.debug("%s unreadable", path, exc_info=True)
            return None
    if not isinstance(reply, dict):
        return None
    return _whole_lines(str(reply.get("text") or ""), reply)


def read_whole(runner: Any, job: str, path: str) -> str | None:
    """A job file whole, in pieces, up to `MAX_HISTORY_BYTES`; None when it cannot be read."""
    pieces: list[str] = []
    offset = 0
    while offset < MAX_HISTORY_BYTES:
        try:
            reply = runner.call(
                "job.read",
                job=job,
                path=path,
                max_bytes=HISTORY_PIECE_BYTES,
                **({"offset": offset} if offset else {}),
                timeout=60.0,
            )
        except Exception:
            log.debug("%s unreadable at %d", path, offset, exc_info=True)
            break
        if not isinstance(reply, dict):
            break
        raw = str(reply.get("text") or "")
        if offset and int(reply.get("offset", -1)) != offset:
            break  # an agent without `offset` sent the start again
        pieces.append(raw)
        offset += len(raw.encode("utf-8"))
        if not raw or offset >= int(reply.get("size") or 0):
            break
    if not pieces:
        return None
    # A last line still being written is left in: the history's lines are JSON, and a cut one
    # does not parse.
    return "".join(pieces)


NEWLINE = "\n"


def _whole_lines(text: str, reply: dict[str, Any]) -> str:  # Any: the agent's JSON
    """``text`` less a first line that starts mid-line and a last line with no newline (cut by
    the cap, or still being written by the solver)."""
    if int(reply.get("offset") or 0) > 0 and NEWLINE in text:
        text = text.split(NEWLINE, 1)[1]
    if not text.endswith(NEWLINE) and NEWLINE in text:
        text = text.rsplit(NEWLINE, 1)[0] + NEWLINE
    return text


class FoamRunExecutor:
    """ADR-0023's `RunExecutor` for `of14.incompressibleFluid`."""

    name = NAME
    kinds = KINDS

    def __init__(self, session: Session, store: Any) -> None:
        self._session = session
        self._store = store
        #: The snapshot per run in flight, so the listener can build the monitor paths.
        self._snapshots: dict[str, SolveSnapshot] = {}
        #: The runs already collected, so a second final event cannot finish one twice.
        self._collected: set[str] = set()
        #: Guards `_collected`, which the runner's event thread and a worker both touch.
        self._lock = threading.Lock()

    @property
    def available(self) -> bool:
        """Whether a host can run this. Answered by the caller's probe, not here."""
        return True

    # ------------------------------------------------------------------ starting

    def start(
        self,
        *,
        run: RunRecord,
        snap: SolveSnapshot,
        runner: Any,
        host: str,
        engine: str | None,
        mesh_job: str,
        resume_job: str = "",
        start_job: str = "",
        start_mode: str = "same",
        mesh_source: Any = None,  # Any: the Runner protocol
    ) -> dict[str, Any]:
        """Write the case, create the job, subscribe, and start it.

        **`copy_from` carries the mesh**, so the agent never re-meshes: the polyMesh is copied
        out of the
        finished mesh job into this one. Without it every solve would need its own mesh and
        the two could
        silently disagree.

        **`resume_job` continues a stopped run** (`run.resume`): the agent copies that job's newest
        time folder in beside the mesh (`latest_time_from`), and the controlDict starts from it
        (`startFrom latestTime`). Everything else is the case a fresh run writes.

        **`start_job` starts a new case from a finished run's last fields** (`run.start`'s
        ``start_from``): the case keeps its own conditions and takes that run's cell values, on the
        same mesh (``start_mode`` ``same``) or through `mapFieldsPar` on another (``map``). With
        ``pushed`` its velocity is pushed out of balance first, and compared after the solve.
        """
        files, steps = case_for(snap)
        if resume_job or start_job:
            steps = free_surface_writer.without_fill(steps)  # the surface is already there
        copy_from: dict[str, Any] | None = None
        relayed: dict[str, bytes] = {}
        if mesh_job and mesh_source is not None:
            # **The mesh is on another host** (ADR-0060): it comes through this computer and goes
            # up with the case, since `copy_from` only reaches jobs of the solving agent.
            if resume_job:
                raise SolveInvalid(
                    "a run can only be resumed on the host that ran it", code="run.no_resume"
                )
            from stokes.run.mesh_relay import relay_mesh
            from stokes.run.upload import host_job_limit

            # What one job may hold is the SOLVING host's own limit (ADR-0062 M5).
            relayed = relay_mesh(mesh_source, mesh_job, host_job_limit(runner.call))
        elif mesh_job:
            copy_from = {"job": mesh_job, "paths": ["constant/polyMesh"]}
            if snap.regions:
                # **Every region's own mesh, and where each cell of the whole mesh went**
                # (ADR-0042): the split wrote them in the mesh job, beside the whole mesh.
                copy_from["paths"] += [
                    "constant/cellToRegion",
                    *(f"constant/{region.name}/polyMesh" for region in snap.regions),
                ]
        if resume_job:
            from stokes.compile.of14.control import resume_control_text

            if copy_from is None:
                raise SolveInvalid(
                    "a run can only be resumed on a generated mesh", code="run.no_resume"
                )
            files["system/controlDict"] = resume_control_text(files["system/controlDict"])
            copy_from["latest_time_from"] = resume_job
        if start_job:
            steps = start_steps(files, start_job, start_mode, quick=maps_quickly(snap)) + steps
            if start_mode == "pushed":
                steps.append(
                    {
                        "name": "fieldChange",
                        "argv": [],
                        "timeout_s": 900,
                        "action": {"op": "field_change", "job": start_job},
                    }
                )
        # **`staging.stage`**: a case carrying a large staged surface goes up in chunks through
        # `job.put`, so a solver run does not hit the agent's 32 MiB `job.create` cap either.
        created = staging.stage(
            runner.call,
            {**files, **relayed},
            steps=steps,
            install=engine,
            label=run.id,
            copy_from=copy_from,
            timeout=300.0,
            reconnect=getattr(runner, "reconnect", None),
        )
        job = str(created["job"])
        self._store.bind_job(run.id, job)
        self._store.update(
            run.id,
            fluids=fluid_constants(snap),
            user_monitors=monitor_records(snap),
            two_fluids=fluid_names(snap),
        )
        self._snapshots[run.id] = snap
        runner.subscribe(lambda name, data: self._on_event(run.id, job, name, data, snap))
        runner.call("job.start", job=job)
        return {"job": job, "steps": len(steps), "files": sorted(files)}

    # **A `cancel` method lived here and hardcoded `runner("local")`.** It had no callers - the
    # cancel path is `RunStore.cancel_run` -> the job's own agent - so it is deleted rather than
    # fixed: a method that would have signalled the LOCAL agent's job id for a remote job is worse
    # than absent, because the next person to wire it up would inherit a silent no-op. The five
    # live sites in `stokes/mesh/service.py` are fixed in place, where the host is resolvable.

    def reattach_and_collect(self, record: Any, state: str, snap: SolveSnapshot | None) -> None:
        """Collect a re-attached run the host already finished. **Opus review item 10.**

        The state comes from the host and the report, history and monitors come from the agent's
        files - the same three reads a live run makes when its job ends. `_collect` is deliberately
        not reused: it is guarded by `_collected`, and a re-attach is a new session's first
        look at a run it never saw start, so the guard would decide what it cannot know.
        """
        from stokes.run.hosts import HostRegistry

        def work() -> None:
            found: dict[str, Any] = {}
            measured: list[dict[str, Any]] | None = None
            history: list[dict[str, Any]] = []
            status: dict[str, Any] = {}
            try:
                runner = HostRegistry.of(self._session).runner(record.host or "local")
                status = runner.call("job.status", job=record.job, timeout=60.0)
                history = _read_history(runner, record.job)
                # **Monitors need the snapshot; the rest does not.** A re-attach whose project has
                # lost its mesh collects the state, the converged split and the residual
                # history, and goes without the monitor values rather than without all of it.
                if snap is not None:
                    found = _read_monitors(runner, record.job, snap)
                measured = read_user_monitors(runner, record.job, record.user_monitors)
            except Exception as exc:
                log.warning(
                    "could not read a re-attached run's files",
                    extra=fields(run=record.id, error=str(exc)[:200]),
                )
            report = solver_report(status)
            self._store.finish(
                record.id,
                state=state,
                report=report,
                history=history,
                monitors=found,
                status=status,
                user_monitors=measured,
            )

        threading.Thread(target=work, name="stokes-run-reattach", daemon=True).start()

    def reattach(self, record: Any, snap: SolveSnapshot) -> None:
        """Take over a run this session did NOT start: one still going, or one already done.

        **Both cases go through the same collection as a live run** (Opus review item 10). Re-attach
        used to set the record's state and stop there, so a host-`done` job came back as `done` with
        **no `converged`, no history and no fields** - and `reusable()` then handed it to the next
        solve as though it had been collected. Routing it through `_collect` reads the same report,
        history and monitors a live run would, which is what makes a re-opened project show what
        actually happened.

        **A running job is re-subscribed**, not left alone. Nothing was listening to it, so it
        stayed `running` for ever: the events went to no one and the record never changed again.

        `_collected` deliberately does not stop this: a re-attach runs once per open, and the set is
        per-executor - a new session has a new executor with an empty set.
        """
        from stokes.run.hosts import HostRegistry

        self._snapshots[record.id] = snap
        try:
            runner = HostRegistry.of(self._session).runner(record.host or "local")
            runner.subscribe(
                lambda name, data: self._on_event(record.id, record.job, name, data, snap)
            )
        except Exception as exc:
            # **A subscription that fails must not lose the run.** The record stays as it is and the
            # caller is told; the alternative - raising - would make opening a project fail over one
            # job on a host that has gone away.
            self._store.update(record.id, error=f"run.reattach: {exc}")

    # ------------------------------------------------------------------ the runner's thread

    def _on_event(
        self, run_id: str, job: str, name: str, data: dict[str, Any], snap: SolveSnapshot
    ) -> None:
        """One agent event. **On the runner's thread: map it and return.**

        The store's `on_event` does the mapping; this only decides what needs a worker. A
        final state
        means the agent's files must be read, which is a round trip, so it is handed to a thread.
        """
        if str(data.get("job") or job) != job:
            return
        self._store.runner_event(run_id, name, {**data, "job": job})
        if name == "job.state" and data.get("step") is None:
            state = str(data.get("state") or "")
            if state in FINAL_STATES:
                self._collect(run_id, job, state, snap)

    def _collect(self, run_id: str, job: str, state: str, snap: SolveSnapshot) -> None:
        """Read the agent's files on a worker thread, then finish on the session thread.

        **At most once per run.** The agent emits a final `job.state` with `step: None` for
        the JOB as
        well as per-step ones, and a listener that acted on each would spawn two workers — the
        second
        reading a report the first had already consumed, and writing `converged: False` over a
        run that
        converged. `_collected` makes the collection idempotent, which is what a listener on a
        shared
        event stream has to be.
        """
        from stokes.run.hosts import HostRegistry

        with self._lock:
            if run_id in self._collected:
                return
            self._collected.add(run_id)

        def work() -> None:
            record = self._store.record(run_id)
            host = (record.host if record is not None else "") or "local"
            found: dict[str, Any] = {}
            measured: list[dict[str, Any]] | None = None
            history: list[dict[str, Any]] = []
            status: dict[str, Any] = {}
            try:
                runner = HostRegistry.of(self._session).runner(host)
                status = runner.call("job.status", job=job, timeout=60.0)
                history = _read_history(runner, job)
                found = _read_monitors(runner, job, snap)
                if record is not None:
                    measured = read_user_monitors(runner, job, record.user_monitors)
            except Exception as exc:
                log.warning(
                    "could not read the run's files",
                    extra=fields(run=run_id, error=str(exc)[:200]),
                )
            report = solver_report(status)
            self._store.finish(
                run_id,
                state=state,
                report=report,
                history=history,
                monitors=found,
                status=status,
                user_monitors=measured,
            )

        threading.Thread(target=work, name="stokes-run-collect", daemon=True).start()


def solver_report(status: dict[str, Any] | None) -> dict[str, Any]:
    """The solver step's report out of a job's status: `reports["solve"]` for a model run, else
    the LAST step's report, which is where the agent files an imported case's (`s2_foamRun`).

    **Measured in the tutorial sweep (2026-11-01):** every imported case finished
    `done_unconverged` with `iterations` taken from the history fallback, because this read
    `reports["solve"]` and the agent keys a case's reports by step name — the report, with its
    `ended` and `converged`, was never seen. The last report wins because the solve is the last
    step of every recipe (mesh steps come first); a status with no reports gives an empty one.
    """
    if not status:
        return {}
    reports = status.get("reports") or {}
    if not isinstance(reports, dict):
        return {}
    chosen = reports.get("solve")
    if isinstance(chosen, dict):
        return chosen
    # **The agent's status keeps the steps as RECORDS** (`{name, state, rc, …}`, `jobs.py`), not
    # names. Sweep 2 (2026-11-01) measured every finished case still `done_unconverged` because
    # `str(record)` matched no report key and the empty report won (finding 11).
    names = [
        str(s.get("name", "")) if isinstance(s, dict) else str(s) for s in status.get("steps") or []
    ] or list(reports)
    for name in reversed(names):
        found = reports.get(name)
        if isinstance(found, dict):
            return found
    return {}


def _read_history(runner: Any, job: str) -> list[dict[str, Any]]:
    """Every block the parser wrote, or [] when there is no file.

    **This is the complete history**, not the rate-limited event stream: the parser appends a
    line per
    completed block and flushes, so reading it back is what makes a finished run's chart whole.
    """
    import json

    text = read_whole(runner, job, HISTORY_FILE)
    if text is None:
        return []
    blocks: list[dict[str, Any]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        try:
            found = json.loads(line)
        except ValueError:
            continue
        if isinstance(found, dict) and "iteration" in found:
            blocks.append(found)
    return blocks


def _read_monitors(runner: Any, job: str, snap: SolveSnapshot | None) -> dict[str, Any]:
    """The last value of each monitor function, keyed by patch.

    **[VERIFY-OF14], measured from T-212's duct run**: the file is
    `postProcessing/<function>(<args>)/<time>/surfaceFieldValue.dat`, with the function's
    ARGUMENTS in
    the directory name (`patchFlowRate(patch=inlet)`), because `#includeFunc` has no `funcName=`.

    **The paths are BUILT, not discovered.** The agent offers `job.read` by exact path and no
    directory
    listing, and the names are not guesses: our own writer emits one flow-rate and one mean-pressure
    function per `monitor_patches` entry, so the executor knows exactly what to ask for. A
    `job.list_files`
    would be a new protocol call for a list this code already has.

    A function that wrote nothing leaves its key out rather than reporting zero: a flow rate
    of zero and
    no flow rate at all mean different things, and only one of them is true.
    """
    found: dict[str, dict[str, Any]] = {}
    if snap is None:  # an imported case's run: its function objects are not Stokes' own
        return found
    # **The energy writer averages `p` and `T` together** (`fields=(p T)`), and OpenFOAM 14 drops
    # the space in the directory name: `patchAverage(patch=outlet,fields=(pT))`, whose rows are
    # `time p T`. Asking for `fields=(p)` there missed the file (ADR-0027 step 5).
    # The area average's `T` is `T_area`, labelled so (2026-11-24): a duty is computed from
    # `T_bulk`, the mass-flow-weighted one, read from its own function below.
    averaged = ("p_mean", "T_area") if snap.energy else ("p_mean",)
    fields = "".join(key.split("_")[0] for key in averaged)
    # **A multi-region case writes each function under its region** (ADR-0042, measured):
    # `postProcessing/<region>/patchFlowRate(patch=<patch>,region=<region>)/0/...`.
    region_of = {
        name: region.name
        for region in snap.regions
        if region.fluid is not None
        for name in region.fluid.monitor_patches
    }
    read = _function_reader(runner, job)
    for patch in snap.monitor_patches:
        entry: dict[str, Any] = {}
        region = region_of.get(patch)
        folder = f"postProcessing/{region}" if region else "postProcessing"
        tail = f",region={region}" if region else ""
        for keys, function, args in (
            (("flow_rate",), "patchFlowRate", f"patch={patch}"),
            # **No space after the comma.** The real directory is
            # `patchAverage(patch=inlet,fields=(p))`; writing `patch=inlet, fields=(p)` with a space
            # produced a path the agent correctly refused, so `p_mean` came back absent from
            # every run
            # and check 3 reported SKIPPED. Found by listing the job tree of a real solve.
            (averaged, "patchAverage", f"patch={patch},fields=({fields})"),
        ):
            values = read(f"{folder}/{function}({args}{tail})", len(keys))
            if values is not None:
                entry.update(zip(keys, values, strict=True))
        if snap.energy:
            from stokes.compile.of14.fluid import bulk_temperature_name

            values = read(f"{folder}/{bulk_temperature_name(patch)}", 1)
            if values is not None:
                entry["T_bulk"] = values[0]
        if entry:
            found[str(patch)] = entry
    return found


def read_user_monitors(
    runner: Any, job: str, records: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Each of the run's monitors with its last value and average, from the job's files."""
    from stokes.run.monitors import summary

    if not records:
        return []
    paths = output_paths(runner, job)
    return [{**r, **summary(r, user_series(runner, job, r, paths))} for r in records]


def output_paths(runner: Any, job: str) -> list[str]:
    """The files a job's function objects wrote, as paths in the job."""
    reply = runner.call("job.outputs", job=job, timeout=60.0)
    files = reply.get("files") if isinstance(reply, dict) else None
    return [str(i.get("path") or "") for i in files or [] if isinstance(i, dict)]


def user_series(
    runner: Any, job: str, record: dict[str, Any], paths: list[str]
) -> list[tuple[float, float]]:
    """A monitor's history so far. **The end of a long file is what is read**: at most
    `MAX_SERIES_BYTES`, so a run of any length shows its latest values."""
    from stokes.run.monitors import files_of, series

    texts = [read_tail(runner, job, p, MAX_SERIES_BYTES) for p in files_of(record, paths)]
    return series(record, [text for text in texts if text is not None])


def _function_reader(runner: Any, job: str) -> Callable[[str, int], list[float] | None]:
    """Reads a function's last values, wherever its run started writing.

    A solver writes its functions' files under the time it started at, `0`. **`foamPostProcess`
    after the solve writes them under the final one** (`-latestTime`; the coupled engine with
    several regions, measured 2026-12-26: `postProcessing/water/bulkT_inlet/11/...`), and that
    number is not known here, so the job is asked for its files, once, when `0` has none."""
    listed: list[str] | None = None

    def read(folder: str, count: int) -> list[float] | None:
        nonlocal listed
        values = _last_values(runner, job, f"{folder}/0/surfaceFieldValue.dat", count)
        if values is not None:
            return values
        if listed is None:
            try:
                listed = output_paths(runner, job)
            except Exception as exc:
                # An agent from before `job.outputs`, or one that is gone: the figure is left out
                log.info(
                    "could not list a run's files", extra=fields(job=job, error=str(exc)[:200])
                )
                listed = []
        times: list[tuple[float, str]] = []
        for path in listed:
            words = path.removeprefix(f"{folder}/").split("/")
            if path.startswith(f"{folder}/") and words[1:] == ["surfaceFieldValue.dat"]:
                with contextlib.suppress(ValueError):
                    times.append((float(words[0]), path))
        return _last_values(runner, job, max(times)[1], count) if times else None

    return read


def _last_values(runner: Any, job: str, path: str, count: int) -> list[float] | None:
    """The last `count` numbers of the last data row of a `surfaceFieldValue.dat`, or None.

    The file is `# Time\\n<time>\\t<value>...` per write, one column per averaged field in the
    order the function names them, so the last row's last `count` fields are the values.
    """
    text = read_tail(runner, job, path, MAX_MONITOR_BYTES)
    if text is None:
        return None
    for raw in reversed(text.splitlines()):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        pieces = line.split()
        if len(pieces) < count + 1:
            continue
        try:
            return [float(piece) for piece in pieces[-count:]]
        except ValueError:
            continue
    return None


#: `mapFieldsPar`'s dictionary: no patch pairs, so every condition of the new case stays its own
#: (keywords from the install's `etc/caseDicts/preProcessing/mapFieldsDict`).
MAP_FIELDS_DICT = Dict((Entry("patchMap", Raw("()")), Entry("cuttingPatches", Raw("()"))))


#: From this many cells on, a steady run's start is mapped by the nearest cell.
QUICK_MAP_CELLS = 50_000


def maps_quickly(snap: SolveSnapshot) -> bool:
    """Whether another mesh's fields go over by the nearest cell. Weighing the cells' overlap takes
    longer than the solve it saves on a large mesh (192 s for 351,000 cells, against 8 s). On a
    small one it costs little and is the better start; a run in time keeps it, since its start is
    part of its answer."""
    return not snap.transient and snap.cells >= QUICK_MAP_CELLS


def start_steps(
    files: dict[str, str], job: str, mode: str, *, quick: bool = False
) -> list[dict[str, Any]]:
    """The steps that give a case a finished run's last fields before anything else runs; on
    another mesh also `mapFieldsPar` and its dictionary, added to ``files``. ``pushed``: the same
    mesh, and the flow pushed out of balance (`stokes_agent.steadiness`).

    ``quick`` maps by the nearest cell (`maps_quickly`)."""
    steps: list[dict[str, Any]] = [
        {
            "name": "startFields",
            "argv": [],
            "timeout_s": 900,
            "action": {"op": "start_fields", "job": job, "mode": mode},
        }
    ]
    if mode == "map":
        files["system/mapFieldsDict"] = render_file(
            "mapFieldsDict", MAP_FIELDS_DICT, location="system"
        )
        steps.append(
            {
                "name": "mapFields",
                "argv": [
                    "mapFieldsPar",
                    "startFrom",
                    "-sourceTime",
                    "latestTime",
                    "-noLagrangian",
                    *(("-mapMethod", "nearest") if quick else ()),
                ],
                "timeout_s": 3600,
            }
        )
    return steps


def case_for(snap: SolveSnapshot) -> tuple[dict[str, str], list[dict[str, Any]]]:
    """The case files and job steps for a snapshot, from the writer its engine names.

    `of14.fluid` (ADR-0027) goes to the energy writer; everything else to the incompressible
    writer, which refuses an engine it does not know. The catalogue still marks `of14.fluid`
    unbuilt, so no run reaches the first branch until ADR-0027 step 5.

    The user's monitors (`stokes.compile.monitors`) go through here once for every engine: checked,
    written by the engines that evaluate them while solving, else evaluated after the run.
    """
    from stokes.compile import monitors

    case = zone_writer.whole_zone_case(snap, _engine_case(monitors.for_writer(snap)))
    files, steps = monitors.finish_case(snap, *case)
    return files, for_cells(steps, snap.cells)


def _engine_case(  # noqa: PLR0911 - one return per writer
    snap: SolveSnapshot,
) -> tuple[dict[str, str], list[dict[str, Any]]]:
    """The files and steps of the writer ``snap.engine`` names."""
    viscosity_writer.validate(snap)
    radiation_writer.refuse_other_engines(snap)
    zone_writer.validate(snap)
    if snap.regions and snap.engine in coupled_writer.ENGINES:
        # FoamWin win.18 (ADR-0055): both coupled solvers run the foamMultiRun case.
        from stokes.compile.coupled import regions as coupled_regions

        return coupled_regions.write(snap), coupled_regions.steps(snap, snap.region_order)
    if snap.regions:
        from stokes.compile.of14 import multi_region

        return multi_region.write(snap), multi_region.steps(snap, snap.region_order)
    if snap.engine in fluid_writer.ENGINES:
        return fluid_writer.write(snap), fluid_writer.steps(snap)
    if snap.engine in adjoint_writer.ENGINES:
        return adjoint_writer.write_adjoint(snap), adjoint_writer.adjoint_steps(snap)
    if snap.engine in coupled_writer.ENGINES:
        return coupled_writer.write(snap), coupled_writer.steps(snap)
    if snap.engine in FREE_SURFACE_ENGINES:
        return free_surface_writer.write(snap), free_surface_writer.steps(snap)
    return solve_write(snap), solve_steps(snap)


#: Registered executors, by the engine id they make a case for. One today.
#: **Every built engine runs through `FoamRunExecutor`** (`case_for` picks the writer), so a
#: re-attached job of any of them is collected by it: listing only the incompressible engine left
#: an `of14.fluid` run re-opened after a restart as "no executor for this engine".
EXECUTORS: dict[str, type[FoamRunExecutor]] = {
    NAME: FoamRunExecutor,
    fluid_writer.ENGINE: FoamRunExecutor,
    species_writer.ENGINE: FoamRunExecutor,
    free_surface_writer.ENGINE: FoamRunExecutor,
    coupled_writer.ENGINE: FoamRunExecutor,
    coupled_writer.GPU_ENGINE: FoamRunExecutor,
    # ADR-0054: gpuSimpleFoam runs the incompressible writer's case (`case_for`).
    "gpu.simple": FoamRunExecutor,
    # ADR-0061: gpuPimpleFoam runs the incompressible writer's transient case.
    "gpu.pimple": FoamRunExecutor,
    # ADR-0062 M4: gpuFluidFoam runs the fluid writer's closed Boussinesq case, gpuVoFFoam the
    # free-surface writer's.
    "gpu.fluid": FoamRunExecutor,
    "gpu.vof": FoamRunExecutor,
    # ADR-0062 M4b: gpuSpeciesFoam runs the species writer's inert case, gpuAdjointFoam the
    # adjoint writer's pressure-loss case.
    "gpu.species": FoamRunExecutor,
    "gpu.adjoint": FoamRunExecutor,
    # ADR-0038: the adjoint case runs like any other; only its writer differs (`case_for`).
    "of14.adjoint": FoamRunExecutor,
}


def executor_for(engine: str) -> type[FoamRunExecutor] | None:
    """The executor for an engine id, or None when this build cannot run it.

    `of14.external` (an imported case, ADR-0029) is looked up here rather than registered above,
    because its module builds on this one.
    """
    if engine == "of14.external":
        from stokes.run.external import ExternalCaseExecutor

        return ExternalCaseExecutor
    return EXECUTORS.get(engine)
