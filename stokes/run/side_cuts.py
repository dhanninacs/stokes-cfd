"""Cuts through finished meshes and runs at one plane, in one form, to be seen side by side.

A mesh is cut by its host (`stokes.mesh.section`), a run by the slices the Results stage already
uses (`RunStore.slice_artifact_for`). Both come out as a `Side` (`stokes.post.side_by_side`): the
cells' outlines on the plane, and for a run one field's values.

**Never on the session thread**: the first cut of a large mesh reads it (seconds), so a cut that is
not held is started on a thread of its own and the caller is told `None`, "ask again". The last few
cuts are kept, so changing the field or the pair costs nothing.

Headless; numpy is imported where it is used.
"""

from __future__ import annotations

import base64
import threading
from collections import OrderedDict
from typing import TYPE_CHECKING, Any

from stokes.errors import ValidationError
from stokes.log import fields, get_logger

if TYPE_CHECKING:
    import numpy as np

    from stokes.model import Project
    from stokes.model.nodes import Node
    from stokes.post.side_by_side import Side

log = get_logger(__name__)

#: Cuts of runs kept per session (a cut of a mesh is kept by `MeshSections`).
KEEP = 8

#: Which two axes lie across and up the picture, for each normal: right-handed, seen from its end.
ACROSS_UP = {"x": (1, 2), "y": (0, 2), "z": (0, 1)}


class CompareInvalid(ValidationError):
    """A comparison that cannot be made as asked."""

    code = "compare.invalid"


def on_plane(positions: Any, axis: str) -> Any:  # Any: numpy arrays, (P, 3) in, (P, 2) out
    """Points in space as points on the picture."""
    return positions[:, ACROSS_UP[axis]]


def model_box(project: Project) -> list[float] | None:
    """The box round every part, `[x0, y0, z0, x1, y1, z1]` in metres; None with no part's box."""
    boxes = [
        [float(v) for v in box]
        for node in project.nodes()
        if node.type == "part"
        and isinstance(box := node.params.get("bbox"), list)
        and len(box) == 6
    ]
    if not boxes:
        return None
    low = [min(b[k] for b in boxes) for k in range(3)]
    return low + [max(b[k] for b in boxes) for k in range(3, 6)]


def middle(project: Project, axis: str) -> float | None:
    """The middle of the model along `axis`, in metres; None for a project with no part's box."""
    box = model_box(project)
    at = "xyz".index(axis)
    return None if box is None else (box[at] + box[at + 3]) / 2.0


class RunCuts:
    """One session's cuts of runs: what is held, and what is being cut."""

    _lock = threading.Lock()
    _by_session: dict[int, RunCuts] = {}

    def __init__(self) -> None:
        self._held: OrderedDict[tuple[str, str, float], Any] = OrderedDict()
        self._errors: dict[tuple[str, str, float], str] = {}
        self._busy: set[tuple[str, str, float]] = set()
        self._guard = threading.Lock()

    @classmethod
    def of(cls, session: Any) -> RunCuts:  # Any: Session
        """The session's cuts, made on first use."""
        with cls._lock:
            return cls._by_session.setdefault(id(session), cls())

    def get(self, store: Any, run: str, axis: str, offset: float) -> Any:  # Any: RunStore
        """`(data, header)` of the cut, or None while it is made; raises what stopped it."""
        key = (run, axis, float(f"{offset:.6g}"))
        with self._guard:
            held = self._held.get(key)
            if held is not None:
                self._held.move_to_end(key)
                return held
            error = self._errors.pop(key, None)
            if error is not None:
                raise CompareInvalid(error, code="compare.no_cut", details={"source": run})
            if key not in self._busy:
                self._busy.add(key)
                threading.Thread(
                    target=self._cut, args=(store, key), name="side-cut", daemon=True
                ).start()
        return None

    def _cut(self, store: Any, key: tuple[str, str, float]) -> None:
        from stokes.mesh.section import plane_of
        from stokes.run.planes import parse_plane

        run, axis, offset = key
        found, error = None, ""
        try:
            plane = plane_of(axis, offset)
            wanted = parse_plane(",".join(repr(v) for v in (*plane["origin"], *plane["normal"])))
            found = store.slice_artifact_for(run, wanted)
            if found is None:
                error = "the run's host could not cut it at this plane"
        except Exception as exc:  # logged, and answered as why there is no cut
            log.warning("a cut to compare failed", extra=fields(run=run), exc_info=True)
            error = str(exc) or type(exc).__name__
        with self._guard:
            self._busy.discard(key)
            if found is None:
                self._errors[key] = error
                return
            self._held[key] = found
            while len(self._held) > KEEP:
                self._held.popitem(last=False)


def run_side(record: Any, loaded: Any, axis: str, field: str, about: tuple[str, str]) -> Side:
    """A run's cut as a side, coloured by `field` ('' for none; a vector's length).

    `record` is the `RunRecord`, `loaded` what `RunCuts.get` answered, `about` the label and note.
    """
    import numpy as np

    from stokes.post.side_by_side import Side
    from stokes.run.fields import SLICE_INDEX, field_array, slice_arrays
    from stokes.run.pressure import in_pascals, pressure_density

    data, header = loaded
    positions, triangles, edges = slice_arrays(data, header)
    values: np.ndarray | None = None
    if field:
        header = in_pascals(header, pressure_density(record))
        if field not in (header["slice"].get("fields") or {}):
            raise CompareInvalid(
                f"the run {about[0]!r} has no field {field!r} on a cut",
                details={"source": record.id, "field": field},
            )
        values = field_array(data, header, SLICE_INDEX, field)
        if values.ndim == 2:
            values = np.linalg.norm(values, axis=1)
    return Side(
        id=str(record.id),
        label=about[0],
        note=about[1],
        points=on_plane(positions, axis),
        triangles=triangles,
        edges=edges,
        values=values,
    )


def field_units(record: Any, loaded: Any, field: str) -> str:
    """The unit `field` is shown in on a run's cut."""
    from stokes.run.pressure import in_pascals, pressure_density

    header = in_pascals(loaded[1], pressure_density(record))
    return str((header.get("units") or {}).get(field, ""))


#: The colours of a mesh of one region, by what its cells are: the five shapes in the host's order
#: (`stokes_agent.cell_kinds.SHAPES`), then the boundary layers from the wall up. The Mesh stage's
#: own (`web/src/viewport/cellTypes.ts`), without the shades for size.
SHAPE_FILLS = ("#2fb7a5", "#9a82dc", "#b99aa8", "#d77fa8", "#3f7fd0")
LAYER_FILLS = (
    "#d7263d", "#df3a3b", "#e64d39", "#ee5f37", "#f46f36", "#f67f37",
    "#f78f39", "#f99f3a", "#faa83b", "#fbad3c", "#fbb13c",
)  # fmt: skip


def _by_type(shapes: Any, layers: Any) -> tuple[Any, tuple[str, ...]]:  # Any: numpy arrays
    """A number per triangle for what its cell is, and a colour for each number."""
    import numpy as np

    most = max(int(layers.max(initial=0)), 1)
    last = len(LAYER_FILLS) - 1
    # As many steps as there are layers, from the wall's red to the top's amber
    step = np.rint((layers.astype("int64") - 1) * last / max(most - 1, 1)).astype("int64")
    numbers = np.where(layers > 0, len(SHAPE_FILLS) + step, np.minimum(shapes, 4))
    return numbers.astype("uint8"), SHAPE_FILLS + LAYER_FILLS


def mesh_side(
    node: Node, answer: dict[str, Any], axis: str, kinds: list[str], about: tuple[str, str]
) -> Side:
    """A mesh's cut (`MeshSections.section`'s answer) as a side, its triangles by region, or by what
    the cells are where there is one region and the host said it."""
    import numpy as np

    from stokes.post.side_by_side import Side

    def read(name: str, kind: str) -> Any:
        return np.frombuffer(base64.b64decode(str(answer.get(name) or "")), dtype=kind)

    names = tuple(str(n) for n in answer.get("names") or [])
    regions = read("regions", "|u1") if len(names) > 1 else None
    fills: tuple[str, ...] = ()
    if regions is None and "counts" in answer:
        regions, fills = _by_type(read("shapes", "|u1"), read("layers", "|u1"))
    return Side(
        id=str(node.id),
        label=about[0],
        note=about[1],
        points=on_plane(read("positions", "<f4").reshape(-1, 3), axis),
        triangles=read("triangles", "<u4"),
        edges=read("edges", "<u4"),
        cells=int(answer.get("cells") or 0),
        regions=regions,
        fills=fills,
        names=names,
        kinds=tuple(kinds),
    )
