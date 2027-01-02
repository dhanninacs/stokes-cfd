"""Mesh, solve, refine where the run says so, and again, until the answer stands still.

`mesh.adapt` is one such round, steered by hand. This does several of them in one go, on a private
copy under `<project>/mesh-rounds/<id>/`, so the live project can be edited meanwhile. Built on the
mesh study (`stokes.api.mesh_study`), with two differences: every round is made in the same copy,
because a round follows the run of the round before, and how many there are is found on the way.

It ends when every number watched has moved by less than the tolerance from one round to the next,
when the next mesh would be over the cell budget, or after the most rounds allowed. A later round
that cannot be meshed or solved ends it too, and the last good one is the answer: a mesh refined
further than the mesher or the solver can take is no reason to lose what there is.

`mesh.adapt_use` then takes the last good round over: its run and the run its mesh followed become
runs of the live project, and the refinement points at the latter.

Headless: the API, the mesh service and the run store; no Qt, VTK or OCP here.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from stokes.api.mesh_study import MeshStudies, MeshStudyError, level_project
from stokes.api.private_runs import copy_geometry, make_mesh, solve
from stokes.api.session import Session
from stokes.errors import StokesError
from stokes.log import get_logger
from stokes.model.project import Project

log = get_logger(__name__)

MOST = 8
PLACE = "rounds.stokes"
SETTLED, BUDGET, LAST, FAILED = "settled", "cells", "rounds", "failed"


def new_round(number: int) -> dict[str, Any]:  # Any: JSON
    return {
        "name": f"round_{number}",
        "state": "queued",
        "step": "",
        "cells": 0,
        "mesh_ok": False,
        "mesh_job": "",
        "run_job": "",
        "run": "",
        "host": "",
        "run_state": "",
        "iterations": 0,
        "seconds": 0.0,
        "values": {},
        "moved": {},
        "error": "",
    }


def finished(record: dict[str, Any]) -> list[dict[str, Any]]:  # Any: JSON
    """The rounds that have an answer, in order."""
    return [level for level in record["levels"] if level["state"] == "done" and level["values"]]


def watched(record: dict[str, Any], values: dict[str, Any]) -> list[str]:  # Any: JSON
    """The outputs that have to stand still: those asked for, else every pressure drop, every share
    of a split flow, every output named with it and, when heat is followed, the heat."""
    if record.get("outputs"):
        asked = [str(key) for key in record["outputs"]]
        if missing := [key for key in asked if key not in values]:
            raise MeshStudyError(
                f"this case has no output {', '.join(missing)}; it has {', '.join(values)}",
                code="mesh.study_invalid",
            )
        return asked
    first = ["pressure_drop", "flow_split", "surface_"]
    if record["follow"].get("field") in ("T", "heat"):
        first.append("heat")
    return [key for key in values if key.startswith(tuple(first))] or list(values)[:1]


def moves(before: dict[str, Any], after: dict[str, Any], keys: list[str]) -> dict[str, float]:
    """How much each output moved, as a part of its new value (Any: {label, units, value})."""
    out = {}
    for key in keys:
        old, new = float(before[key]["value"]), float(after[key]["value"])
        out[key] = abs(new - old) / max(abs(new), 1e-300) if new != old else 0.0
    return out


class MeshRounds(MeshStudies):
    """The session's rounds: the records on disk, and the one under way."""

    KEY = "mesh_rounds"
    FOLDER = "mesh-rounds"
    EVENT = "mesh_rounds"
    STEPS = ("mesh", "solve", "results")
    NONE_YET = "nothing was refined in rounds yet; start with mesh.adapt_rounds"

    def _named_right(self, names: list[Any]) -> bool:  # Any: JSON
        return 0 < len(names) <= MOST and names == [f"round_{n}" for n in range(len(names))]

    def prepare(self, record: dict[str, Any], project: Project) -> None:  # Any: JSON
        """Write the one copy every round is made in. A refinement from an earlier run is left out:
        the rounds start from the sizes the user set."""
        from stokes.mesh.refinements import refinement_nodes
        from stokes.model.persist import save_project

        made = level_project(project, 1.0)
        for node in list(refinement_nodes(made)):
            if node.params.get("shape") == "solution":
                made.remove(node.id)
        save_project(made, self.folder(str(record["id"])) / PLACE)

    def place(self, record: dict[str, Any]) -> Path:  # Any: JSON
        return Path(str(record["home"])) / self.FOLDER / str(record["id"]) / PLACE

    def _run_level(self, record: dict[str, Any], level: dict[str, Any]) -> None:  # Any: JSON
        from stokes.geometry.store import GeometryStore

        began = time.monotonic()
        number = record["levels"].index(level)
        before = record["levels"][number - 1] if number else None
        place = self.place(record)
        self._delete_jobs(level)  # what an interrupted attempt left on the host
        self._step(record, level, "mesh", cells=0, values={}, moved={}, run="", run_state="")
        copy_geometry(Path(str(record["home"])), place)
        session = Session()
        session.private = True
        with self._lock:
            self._private = session
        try:
            session.execute("project.open", path=str(place))
            if before is not None:
                session.execute("mesh.adapt", run=before["run"], **record["follow"])
            if not self._made(record, level, session):
                return
            self._solved(record, level, session, before)
            session.execute("project.save")
        except StokesError as exc:
            if before is None or self._stop.is_set():
                raise
            self._end(record, level, FAILED, exc.message)
            return
        finally:
            with self._lock:
                self._private = None
            try:
                GeometryStore.of(session).close()
            except StokesError:
                log.warning("the rounds' session did not close cleanly", exc_info=True)
        with self._lock:
            level.update(state="done", step="", seconds=time.monotonic() - began)
            self._decide(record, level)
        self._write(record)

    def _made(self, record: dict[str, Any], level: dict[str, Any], session: Session) -> bool:
        """Mesh the round; False when the mesh is over the budget, which ends the rounds."""

        def noted(job: str, host: str) -> None:
            self._step(record, level, "mesh", mesh_job=job, host=host)

        made = make_mesh(session, force=True, noted=noted, check=self._check)
        cells = int(made["cells"])
        self._step(record, level, "solve", cells=cells, mesh_ok=bool(made["ok"]))
        if cells <= int(record["max_cells"]):
            return True
        said = f"{cells:,} cells, more than the {int(record['max_cells']):,} allowed"
        if record["levels"].index(level) == 0:
            raise MeshStudyError(f"the first mesh has {said}", code="mesh.study_too_large")
        self._end(record, level, BUDGET, f"its mesh has {said}, so it was not solved")
        return False

    def _solved(
        self,
        record: dict[str, Any],
        level: dict[str, Any],
        session: Session,
        before: dict[str, Any] | None,
    ) -> None:
        from stokes.api.mesh_study_outputs import read_outputs

        def noted(job: str) -> None:
            self._step(record, level, "solve", run_job=job)

        start = str(before["run"]) if before is not None else ""
        host = str(level["host"])
        ended = solve(session, host, force=True, noted=noted, check=self._check, start_from=start)
        self._step(
            record, level, "results", run_state=str(ended["state"]), run=str(ended.get("id") or "")
        )
        values = read_outputs(session, list(record.get("surfaces") or []))
        keys = watched(record, values)
        moved = moves(before["values"], values, keys) if before is not None else {}
        with self._lock:
            level.update(values=values, moved=moved, iterations=int(ended.get("iterations") or 0))

    def _decide(self, record: dict[str, Any], level: dict[str, Any]) -> None:  # Any: JSON
        """End the rounds here, or put the next one on the list the worker goes through."""
        moved = level["moved"]
        if moved and max(moved.values()) <= float(record["tolerance"]):
            record["ended"] = SETTLED
        elif len(record["levels"]) >= int(record["rounds"]):
            record["ended"] = LAST
        elif level is record["levels"][-1]:
            record["levels"].append(new_round(len(record["levels"])))

    def _end(self, record: dict[str, Any], level: dict[str, Any], why: str, error: str) -> None:
        """A later round that gives no answer: noted on it, and the rounds end with the last one."""
        with self._lock:
            level.update(state="left", step="", error=error)
            record["ended"] = why
        self._write(record)

    def _delete_jobs(self, level: dict[str, Any]) -> list[str]:  # Any: JSON
        """**A round's mesh is gone once the next one is made** in the same copy, so a job that is
        not there any more is not one left over."""
        from stokes.run.hosts import HostRegistry

        for key in ("run_job", "mesh_job"):
            job = str(level.get(key) or "")
            if not job:
                continue
            try:
                host = str(level.get("host") or "local")
                HostRegistry.of(self._session).runner(host).call("job.status", job=job, timeout=30)
            except StokesError as exc:
                if exc.code == "agent.not_found":
                    level[key] = ""
        return super()._delete_jobs(level)


def go_on(record: dict[str, Any], most: int | None, max_cells: int | None) -> None:  # Any: JSON
    """Make a record that has stopped ready to start again; refuses one with no more to do."""
    from stokes.api.mesh_study import UNFINISHED

    ended = str(record.get("ended") or "")
    if most is not None:
        record["rounds"] = max(int(most), len(record["levels"]))
    if max_cells is not None:
        record["max_cells"] = int(max_cells)
    if record["state"] == "done":
        last = record["levels"][-1]
        if ended == LAST and int(record["rounds"]) > len(record["levels"]):
            record["levels"].append(new_round(len(record["levels"])))
        elif ended == LAST:
            raise MeshStudyError("say how many rounds to allow now", code="mesh.study_invalid")
        elif ended == BUDGET and last["cells"] > int(record["max_cells"]):
            raise MeshStudyError(
                f"the next mesh has {last['cells']:,} cells; allow that many with max_cells",
                code="mesh.study_invalid",
            )
        elif ended == SETTLED:
            raise MeshStudyError(
                "these rounds have settled; there is nothing to resume", code="mesh.study_invalid"
            )
    elif record["state"] not in UNFINISHED:
        raise MeshStudyError(
            f"these rounds are {record['state']}; there is nothing to resume",
            code="mesh.study_invalid",
        )
    record["ended"] = ""


def answer(record: dict[str, Any]) -> dict[str, Any]:  # Any: JSON
    """The record as a caller reads it: each round, its numbers, and how it ended in words."""
    from stokes.api.mesh_study_outputs import percent

    keep = ("name", "state", "step", "cells", "mesh_ok", "run_state", "iterations", "seconds")
    rows = [
        {k: level[k] for k in (*keep, "values", "moved", "error")} for level in record["levels"]
    ]
    out = {
        k: record.get(k)
        for k in ("id", "state", "error", "follow", "tolerance", "rounds", "max_cells", "seconds")
    }
    out |= {"levels": rows, "ended": record.get("ended") or ""}
    good = finished(record)
    keys = watched(record, good[-1]["values"]) if good else []
    out["watched"] = keys
    if record["state"] != "done" or not good:
        return out
    last = good[-1]
    said = []
    for key in keys:
        one = last["values"][key]
        text = f"{one['label']} {float(one['value']):.5g} {one['units']}".strip()
        move = last["moved"].get(key)
        said.append(text if move is None else f"{text} ({percent(move)} from the round before)")
    times = len(good) - 1
    how = f"refined {times} time{'' if times == 1 else 's'}" if times else "not refined"
    why = {
        SETTLED: "It has settled.",
        LAST: "It has not settled yet: allow more rounds.",
        BUDGET: "It has not settled yet: the next mesh would be over the cell budget.",
        FAILED: f"It stopped there: {record['levels'][-1]['error']}",
    }[str(record["ended"])]
    found = "; ".join(said)
    cautions = [
        f"{level['name']} stopped before it converged, so part of what moved is the solver's."
        for level in good[-2:]
        if level["run_state"] == "done_unconverged"
    ]
    if record["ended"] != SETTLED and (stuck := _not_slowing(good, keys)):
        labels = ", ".join(str(last["values"][key]["label"]) for key in stuck)
        cautions.append(
            f"Each round moves the {labels} about as far as the one before, so more rounds may "
            "never settle it. A uniform speed at an inlet whose edge is a wall does this to the "
            "pressure there: give the inlet a developed profile, or watch surfaces inside the "
            "flow instead."
        )
    return {
        **out,
        "settled": record["ended"] == SETTLED,
        "verdict": f"{found[:1].upper()}{found[1:]}, with {last['cells']:,} cells, {how}. {why}",
        "cautions": cautions,
        "next": [{"command": name, "params": given} for name, given in _next(record, times)],
    }


def _not_slowing(good: list[dict[str, Any]], keys: list[str]) -> list[str]:  # Any: JSON
    """The outputs whose last move is no smaller than three quarters of the one two rounds before:
    a second-order answer on meshes that get finer moves by a quarter to a half each time."""
    if len(good) < 4:
        return []
    return [key for key in keys if good[-1]["moved"][key] >= 0.75 * good[-3]["moved"][key] > 0.0]


def _next(record: dict[str, Any], times: int) -> list[tuple[str, dict[str, Any]]]:  # Any: JSON
    """What there is to do with rounds that are done: go on, or take the last one over."""
    ended, most = str(record["ended"]), len(record["levels"])
    out: list[tuple[str, dict[str, Any]]] = []
    if ended == FAILED:
        out.append(("mesh.adapt_resume", {}))
    elif ended == LAST and most < MOST:
        out.append(("mesh.adapt_resume", {"rounds": min(MOST, most + 2)}))
    elif ended == BUDGET:
        out.append(("mesh.adapt_resume", {"max_cells": record["levels"][-1]["cells"]}))
    return [("mesh.adapt_use", {}), *out] if times else out


def take_over(session: Session, rounds: MeshRounds, record: dict[str, Any]) -> tuple[str, str]:
    """Make the last good round's run, and the one its mesh followed, runs of the live project.
    Returns their ids: (the run to follow, the finished run). Their jobs are then the project's, and
    removing the rounds leaves them."""
    import json

    from stokes.run.records import MAX_RECORD_BYTES, RunRecord
    from stokes.run.store import RunStore, runs_dir

    good = finished(record)
    if len(good) < 2:
        raise MeshStudyError(
            "no round refined the mesh, so there is nothing to take over", code="mesh.study_invalid"
        )
    store = RunStore.of(session)
    private = Session()
    private.private = True
    private.project_path = rounds.place(record)
    for level in good[-2:]:
        path = runs_dir(private) / str(level["run"]) / "record.json"
        if store.record(str(level["run"])) is not None:
            continue
        if not path.is_file() or path.stat().st_size > 2 * MAX_RECORD_BYTES:
            raise MeshStudyError("the rounds' runs are gone", code="mesh.study_damaged")
        found = RunRecord.from_dict(json.loads(path.read_text(encoding="utf-8")))
        found.name = f"Refined, {level['name'].replace('_', ' ')}"
        store.add(found)
        level["run_job"] = ""
    rounds._write(record)
    return str(good[-2]["run"]), str(good[-1]["run"])
