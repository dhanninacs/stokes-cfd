"""geometry.details: a body's small details, how large and where, and the call that removes them.

**Why** (ADR-0073): the smallest hole or strip of a CAD model sets the size of the cells round it.
Every preparation tool lets a person look for details of a kind up to a size, look at them and take
them away. This is the looking, for a person's panel and for an agent: the kinds with their counts
and smallest sizes, each detail with its place and faces, and `do`, the `clean_up` operation that
removes the ones up to the sizes asked about.

The details are found by the B-rep check's job (`stokes.geometry.checkstore`), off the thread that
commands run on. Read-only and not journaled.
"""

from __future__ import annotations

from typing import Any

from stokes.api.commands.selection import _checkable, _Geometry
from stokes.api.registry import CommandContext, ParamDef, command
from stokes.errors import ValidationError
from stokes.geometry.details import KINDS, MERGED, SHARP, SIZE_IS
from stokes.geometry.model import BREPLESS_FAMILIES

REMOVED: tuple[str, ...] = tuple(kind for kind in KINDS if kind not in SHARP)
"""The kinds `clean_up` takes away."""
SUGGESTED: tuple[str, ...] = tuple(k for k in REMOVED if k not in ("voids", "small_bodies"))
"""The kinds a size is suggested for: a hollow or a loose body is there for a reason more often."""
SHARE = 0.01
"""The size suggested when there is no mesh setting to go by, as a share of the body."""


def _limits(project: Any, given: Any) -> dict[str, float]:  # Any: Project, JSON
    """The sizes asked about, in metres: numbers, or quantities such as '2 [mm]'."""
    from stokes.api.commands.mesh_refine import _length

    if not isinstance(given, dict):
        raise ValidationError(
            "limits is an object of sizes, such as {holes: '2 [mm]'}",
            details={"parameter": "limits"},
        )
    unknown = sorted(set(given) - set(REMOVED))
    if unknown:
        raise ValidationError(
            f"no size can be given for {unknown[0]!r}; the kinds are {', '.join(REMOVED)}",
            details={"parameter": "limits"},
        )
    out = {name: _length(project, value, name) for name, value in given.items()}
    if any(size < 0.0 for size in out.values()):
        raise ValidationError("a size cannot be negative", details={"parameter": "limits"})
    return {name: size for name, size in out.items() if size > 0.0}


def _cell(project: Any, box: Any) -> float:  # Any: Project, the part's bbox
    """The size below which a detail costs cells: a mesh cell, or a hundredth of the body."""
    import math

    from stokes.mesh.model import SETTINGS_PATH

    settings = project.find(SETTINGS_PATH)
    value = settings.params.get("base_size") if settings is not None else None
    base = float(getattr(value, "value", 0.0) or 0.0)
    if isinstance(box, (list, tuple)) and len(box) == 6:
        across = math.dist(box[:3], box[3:])
        return min(base, 0.1 * across) if base > 0.0 else SHARE * across
    return base


@command(
    "geometry.details",
    params=(
        ParamDef("part", "string", description="The body: id or path."),
        ParamDef(
            "limits",
            "object",
            required=False,
            description="Sizes up to which a kind is wanted, such as {holes: '2 [mm]', fillets: "
            "'1 [mm]'}: " + ", ".join(REMOVED) + ". Left out, one size is suggested for all.",
        ),
        ParamDef(
            "most", "integer", required=False, default=20, description="Details listed per kind."
        ),
        ParamDef(
            "wait",
            "boolean",
            required=False,
            default=False,
            description="Return only when they are found (scripts); a client asks again instead.",
        ),
    ),
    mutates=False,
)
def geometry_details(
    ctx: CommandContext,
    part: str,
    limits: dict[str, Any] | None = None,  # Any: JSON sizes
    most: int = 20,
    wait: bool = False,
) -> dict[str, Any]:  # Any: JSON
    """A body's small details by kind, the smallest first: `holes`, `pockets`, `bosses`, `fillets`,
    `chamfers`, `short_edges`, `narrow_faces`, `small_faces`, `voids`, `small_bodies`, and the sharp
    places where boundary layers end: `spikes`, `knife_edges`, `cracks`.

    Each kind has its `count`, its `smallest` and what the size `size_is`; `within` counts those up
    to the size in `limits`, and `list` has each one's size, place (`at`) and `faces`, metres and
    degrees. A detail with a boundary on it has its name in `boundary`. `do` is the `clean_up`
    operation that removes those within, but for the ones with a boundary: they are in its `keep`,
    faces to which you can add others to spare. `running` true: ask again in a moment.
    """
    from stokes.geometry.checkstore import CheckStore
    from stokes.geometry.shapes import part_spec

    geo = _Geometry(ctx)
    nodes = geo.part_nodes(part)
    if len(nodes) != 1:
        raise ValidationError(f"{part} names {len(nodes)} bodies; name one", details={"part": part})
    if not 1 <= int(most) <= 200:
        raise ValidationError("most is 1 to 200", details={"parameter": "most"})
    node = nodes[0]
    out: dict[str, Any] = {"part": node.id, "path": node.path, "running": False, "kinds": {}}
    if node.params.get("family") in BREPLESS_FAMILIES or not _checkable(geo, node):
        return out | {
            "skipped": "a mesh or an implicit body has no CAD faces to look at. For an STL, "
            "mesh.configure's surface_step 'clean' closes its holes and drops its loose pieces"
        }
    wanted = _limits(geo.project, limits) if limits is not None else None
    checks, basis = CheckStore.of(ctx.session), geo.store.basis(node)
    found = checks.details(node.id, basis)
    if found is None:
        if wait and geo.store.blocks_session():
            raise ValidationError("wait=true would block the server; ask again instead")
        if not checks.running(node.id):
            spec = part_spec(node, geo.store.shape_dir(), basis)
            checks.start([spec], {node.id: basis}, project=geo.project)
        if wait:
            checks.wait(node.id)
            found = checks.details(node.id, basis)
        if found is None:
            return out | ({"skipped": "the body could not be read"} if wait else {"running": True})
    if "skipped" in found:
        return out | {"skipped": str(found["skipped"])}
    cell = _cell(geo.project, node.params.get("bbox"))
    if wanted is None:
        # What is merged into its neighbours distorts them, so only what is far smaller than a cell
        wanted = {k: cell * (0.1 if k in MERGED else 1.0) for k in SUGGESTED}
    held = _boundaries(geo, node)
    answer = _answer(node, found["kinds"], wanted, held, int(most))
    return out | answer | {"suggested_size": cell}


def _boundaries(geo: _Geometry, node: Any) -> dict[int, str]:  # Any: Node
    """The boundary on each face of the body that has one."""
    from stokes.api.commands.setup_plan import stored_members

    held: dict[int, str] = {}
    for boundary in geo.project.nodes():
        tag = geo.project.find(str(boundary.params.get("tag") or ""))
        if boundary.type != "boundary" or tag is None or boundary.params.get("kind") == "wall":
            continue
        for member in stored_members(tag):
            if str(member.part) == str(node.id):
                for low, high in member.faces or ():
                    held.update(dict.fromkeys(range(low, high + 1), str(boundary.name)))
    return held


def _answer(
    node: Any,
    found: dict[str, Any],
    sizes: dict[str, float],
    held: dict[int, str],
    most: int,
) -> dict[str, Any]:  # Any: Node, JSON
    kinds: dict[str, Any] = {}
    keep: set[int] = set()
    for kind in KINDS:
        entry = found.get(kind) or {}
        if not entry.get("count"):
            continue
        rows, limit = entry["list"], sizes.get(kind)
        told: list[dict[str, Any]] = []  # Any: JSON
        for row in rows:
            names = sorted({held[f] for f in row["faces"] if f in held})
            own = {k: v for k, v in row.items() if k != "kind"}
            told.append(own | ({"boundary": ", ".join(names)} if names else {}))
        within = [r for r in told if limit is not None and r["size"] <= limit * (1 + 1e-6)]
        keep |= {f for r in within if "boundary" in r for f in r["faces"] if f in held}
        kinds[kind] = {
            "count": entry["count"],
            "smallest": rows[0]["size"],
            "size_is": SIZE_IS[kind],
            "unit": "deg" if kind in SHARP else "m",
            "removable": kind in REMOVED,
            "within": sum("boundary" not in r for r in within),
            "list": told[:most],
        }
    use: dict[str, Any] = {
        k: f"{sizes[k]:.9g} [m]" for k in sizes if kinds.get(k, {}).get("within")
    }
    answer: dict[str, Any] = {"kinds": kinds}
    if use:
        if keep:
            use["keep"] = [{"part": node.id, "faces": sorted(keep)}]
        params = {"type": "clean_up", "inputs": [node.id], "params": use}
        answer["do"] = {"command": "operation.create", "params": params}
    return answer
