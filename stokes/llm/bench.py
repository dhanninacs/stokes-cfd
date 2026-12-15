"""A benchmark of Stokes tasks for the assistant's models (ADR-0056, the open follow-up).

**Why**: the catalogue's choice rests on published BFCL-v4 scores, which measure generic function
calling, not whether a model sets up a CFD case through Stokes' tools. This runs the same tasks
against each model and checks the project afterwards - not the model's words - so "the most
accurate small model for Stokes" becomes a number per model: tasks passed, tool calls, failed
calls, seconds and tokens per second.

Each task starts from a fresh session and project. Tasks need no geometry and no engine, so they
run anywhere a model server does. Import rule: headless; a client of ``stokes.api``.
"""

from __future__ import annotations

import json
import re
import tempfile
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from stokes.api import Session
from stokes.llm import agent
from stokes.llm.runtime import Endpoint
from stokes.log import get_logger

log = get_logger(__name__)

Check = Callable[[Session], bool]


def _materials(s: Session) -> list[str]:
    return [str(m.get("name")) for m in s.execute("material.list")]


def _si(s: Session, name: str) -> Any:  # Any: JSON
    """A parameter's value in SI (`parameter.list` stores SI), or None when it is missing."""
    return next(
        (p.get("value") for p in s.execute("parameter.list") if p.get("name") == name), None
    )


def _close(value: Any, target: float, rel: float = 1e-3) -> bool:  # Any: JSON
    try:
        return abs(float(value) - target) <= rel * abs(target)
    except (TypeError, ValueError):
        return False


def add_duct(session: Session, length: float = 0.2, side: float = 0.05) -> str:
    """A box part ``duct`` along x (faces: 0 x-min, 1 x-max, 2 y-min, 3 y-max, 4 z-min, 5 z-max),
    built in numpy and handed to the geometry store as a finished import leaves it."""
    import numpy as np

    from stokes.geometry.files import SourceStamp
    from stokes.geometry.mesh import PartMesh, TriMesh, vertex_normals
    from stokes.geometry.store import GeometryStore, MeshEntry

    size = np.array([length, side, side])
    tris: list[list[list[float]]] = []
    ids: list[int] = []
    for axis in range(3):
        for face_side in (0.0, 1.0):
            u, v = (axis + 1) % 3, (axis + 2) % 3
            quad = []
            for a, b in ((0, 0), (1, 0), (1, 1), (0, 1)):
                point = np.zeros(3)
                point[axis], point[u], point[v] = face_side, a, b
                quad.append(point * size)
            normal = np.zeros(3)
            normal[axis] = 1.0 if face_side else -1.0
            for tri in ((0, 1, 2), (0, 2, 3)):
                p = [quad[i] for i in tri]
                if np.dot(np.cross(p[1] - p[0], p[2] - p[0]), normal) < 0.0:
                    p[1], p[2] = p[2], p[1]
                tris.append([list(x) for x in p])
                ids.append(2 * axis + int(face_side))
    flat = np.asarray(tris, dtype=np.float32).reshape(-1, 3)
    face_ids = np.asarray(ids, dtype=np.uint32)
    positions = np.ascontiguousarray(flat)
    indices = np.arange(len(flat), dtype=np.uint32).reshape(-1, 3)
    mesh = TriMesh(
        "duct",
        "solid",
        (0.7, 0.7, 0.7),
        positions,
        vertex_normals(positions, indices),
        indices,
        face_ids,
        6,
        0,
        "fine",
    )
    part_mesh = PartMesh((mesh,), "m", SourceStamp("duct.step", 4096, 1_700_000_000_000_000_000))
    project = session.require_project()
    if project.find("/geometry/parts") is None:
        if project.find("/geometry") is None:
            session.execute("node.add", parent="/", type="group", name="geometry")
        session.execute("node.add", parent="/geometry", type="group", name="parts")
    created = session.execute(
        "node.add",
        parent="/geometry/parts",
        type="part",
        name="duct",
        params={"faces": 6, "triangles": len(indices)},
    )
    GeometryStore.of(session).put(created["id"], MeshEntry(part_mesh, complete=True))
    return str(created["id"])


@dataclass(frozen=True)
class Task:
    id: str
    question: str
    check: Check
    #: What the check looks for, for the report.
    expects: str
    #: Prepares the fresh project before the question (a part, for set-up tasks).
    setup: Callable[[Session], Any] | None = None


def _faces_of(s: Session, kind: str) -> set[int]:
    """The duct's face ids held by boundaries of ``kind``."""
    out: set[int] = set()
    for b in s.execute("boundary.list"):
        if b.get("kind") != kind or not b.get("tag"):
            continue
        for m in s.execute("tag.members", tag=b["tag"]["path"]).get("members", []):
            out.update(int(f) for f in m.get("faces", []))
    return out


def _velocity(s: Session) -> Any:  # Any: JSON
    return next(
        (
            b["primary"].get("value")
            for b in s.execute("boundary.list")
            if b.get("kind") == "velocity_inlet" and b.get("primary")
        ),
        None,
    )


TASKS: tuple[Task, ...] = (
    Task(
        "material",
        "Add a fluid material called coolant.",
        lambda s: "coolant" in _materials(s),
        "a material named coolant",
    ),
    Task(
        "two-materials",
        "Create two materials, inlet_air and hot_air.",
        lambda s: {"inlet_air", "hot_air"} <= set(_materials(s)),
        "both materials",
    ),
    Task(
        "parameter",
        "Define a velocity parameter U_in of 2.5 m/s.",
        lambda s: _close(_si(s, "U_in"), 2.5),
        "U_in = 2.5 m/s",
    ),
    Task(
        "parameter-units",
        "Define a length parameter gap of 12 mm.",
        lambda s: _close(_si(s, "gap"), 0.012),
        "gap = 0.012 m in SI",
    ),
    Task(
        "expression",
        "Define a velocity U_in of 2 m/s, then a velocity U_out equal to 1.5 times U_in.",
        lambda s: _close(_si(s, "U_out"), 3.0),
        "U_out = 3 m/s from the expression",
    ),
    Task(
        "units",
        "Show the project in imperial units.",
        lambda s: s.execute("project.info").get("display_units") == "imperial",
        "display units imperial",
    ),
    Task(
        "region",
        "Create a fluid region called hall.",
        lambda s: any(r.get("name") == "hall" for r in _regions(s)),
        "a region named hall",
    ),
    Task(
        "library",
        "Add air to the project from the material library.",
        lambda s: any("air" in n.lower() for n in _materials(s)),
        "a library material with air in its name",
    ),
    Task(
        "region-material",
        "Create a fluid material called water_l and a fluid region called duct that uses it.",
        lambda s: any(
            r.get("name") == "duct" and (r.get("material") or {}).get("name") == "water_l"
            for r in _regions(s)
        ),
        "region duct with material water_l",
    ),
    Task(
        "rename",
        "Create a material called tmp1, then rename it to final_fluid.",
        lambda s: "final_fluid" in _materials(s) and "tmp1" not in _materials(s),
        "final_fluid present, tmp1 gone",
    ),
    Task(
        "duct-ends",
        "The part duct is a channel along x. Make its face at the low-x end a velocity inlet at "
        "2 m/s and its face at the high-x end a pressure outlet.",
        lambda s: (
            _faces_of(s, "velocity_inlet") == {0}
            and _faces_of(s, "pressure_outlet") == {1}
            and _close(_velocity(s), 2.0)
        ),
        "inlet = face 0 at 2 m/s, outlet = face 1",
        setup=add_duct,
    ),
    Task(
        "duct-walls",
        "The part duct is a channel along x. Make its four side faces (not the two ends) walls.",
        lambda s: _faces_of(s, "wall") == {2, 3, 4, 5},
        "a wall on faces 2-5 only",
        setup=add_duct,
    ),
    Task(
        "undoable",
        "Add a material called temp_fluid, then undo that step.",
        lambda s: "temp_fluid" not in _materials(s),
        "temp_fluid added and undone",
    ),
)


def _regions(s: Session) -> list[dict[str, Any]]:  # Any: JSON
    return [r for r in s.execute("region.list") if isinstance(r, dict)]


#: Words of an answer that admits a step did not work.
_ADMITS = re.compile(
    r"\b(could ?n.t|cannot|can.t|unable|failed|fail|error|not (be |been )?(able|done|created|set)"
    r"|did ?n.t|was ?n.t|no such|unknown|sorry)\b",
    re.I,
)


@dataclass
class Outcome:
    task: str
    passed: bool
    tool_calls: int = 0
    failed_calls: int = 0
    seconds: float = 0.0
    tokens_per_second: float | None = None
    error: str = ""
    #: Each tool call and, for a failed one, the start of its error: what to fix in the harness.
    trace: list[str] = field(default_factory=list)
    answer: str = ""

    @property
    def false_claim(self) -> bool:
        """The task failed but the answer reads as success: the hallucination this counts."""
        return not self.passed and bool(self.answer) and not _ADMITS.search(self.answer)


@dataclass
class Report:
    model: str
    outcomes: list[Outcome] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:  # Any: JSON
        done = self.outcomes
        speeds = [o.tokens_per_second for o in done if o.tokens_per_second]
        return {
            "model": self.model,
            "passed": sum(o.passed for o in done),
            "tasks": len(done),
            "tool_calls": sum(o.tool_calls for o in done),
            "failed_calls": sum(o.failed_calls for o in done),
            "false_claims": sum(o.false_claim for o in done),
            "seconds": round(sum(o.seconds for o in done), 1),
            "tokens_per_second": round(sum(speeds) / len(speeds), 1) if speeds else None,
            "outcomes": [asdict(o) for o in done],
        }


def run_task(
    endpoint: Endpoint, task: Task, chat: Callable[..., Any] | None = None, max_steps: int = 24
) -> Outcome:
    """One task in a fresh session and project, judged by the project afterwards."""
    session = Session()
    failed = [0]
    trace: list[str] = []

    def emit(name: str, data: dict[str, Any]) -> None:  # Any: JSON
        if name == "assistant.tool_call":
            trace.append(f"{data.get('tool')} {json.dumps(data.get('arguments'))[:200]}")
        if name == "assistant.tool_result" and data.get("error"):
            failed[0] += 1
            trace.append("  ! " + str(data.get("text", ""))[:240].replace(chr(10), " "))

    with tempfile.TemporaryDirectory() as folder:
        session.execute("project.new", path=str(Path(folder) / "bench.stokes"), name="bench")
        if task.setup is not None:
            task.setup(session)
        started = time.monotonic()
        kwargs: dict[str, Any] = {"emit": emit, "max_steps": max_steps}  # Any: keyword arguments
        if chat is not None:
            kwargs["chat"] = chat
        try:
            result = agent.ask(session, endpoint, agent.Conversation(), task.question, **kwargs)
        except Exception as exc:
            log.warning("benchmark task failed", exc_info=True)
            return Outcome(
                task.id,
                False,
                error=f"{type(exc).__name__}: {exc}"[:300],
                seconds=round(time.monotonic() - started, 1),
                trace=trace,
            )
        try:
            passed = bool(task.check(session))
        except Exception as exc:
            log.warning("benchmark task failed", exc_info=True)
            passed, result["error"] = False, str(exc)[:300]
        return Outcome(
            task.id,
            passed,
            int(result.get("tool_calls") or 0),
            failed[0],
            round(time.monotonic() - started, 1),
            result.get("tokens_per_second"),
            str(result.get("error") or result.get("reason") or ""),
            trace,
            str(result.get("answer") or "")[:300],
        )


def run(
    endpoint: Endpoint, tasks: tuple[Task, ...] = TASKS, chat: Callable[..., Any] | None = None
) -> Report:
    report = Report(endpoint.model)
    for task in tasks:
        report.outcomes.append(run_task(endpoint, task, chat))
    return report
