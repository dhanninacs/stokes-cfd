"""cad.*: a parametric solid model in one call, read back as one document, changed by dimension.

**Why** (ADR-0065). ``operation.create`` makes one feature and answers with the part the next one
needs, so an assistant modelling a flange made a dozen calls, listed edges to round one and lost its
place when a call failed. A recipe (:mod:`stokes.api.cad_recipe`) says the whole part: the
parameters, the features by name, the faces and edges by rule. It is checked before anything is
made, and what it makes is the same tree the window shows, so a person can take over at any step and
a study can vary any of its dimensions.

``cad.build``     make features, in order; stops at the first that fails and says which and why
``cad.recipe``    the model as a recipe
``cad.update``    change parameters or features, rebuild, and find the boundary tags again
``cad.features``  the feature types and the parameters of each

**Waiting.** Features are made one after the other by the geometry worker. Called from Python, the
command line or an MCP server of its own, the commands wait and answer with the bodies. In the app's
server a wait would stop the window, so there they answer ``started`` and the result follows as a
``cad.done`` or ``cad.failed`` event (``stokes_wait`` waits for either), with ``cad.step`` for each
feature.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from functools import partial
from typing import TYPE_CHECKING, Any

from stokes.api import cad_recipe
from stokes.api.registry import CommandContext, ParamDef, command
from stokes.errors import StokesError, ValidationError
from stokes.geometry.errors import OperationFailed
from stokes.geometry.model import OPERATION_COMMON, OPERATIONS_PATH, TAGS_PATH
from stokes.log import get_logger
from stokes.model import Command, Composite, QuantityValue, SetParam
from stokes.model.project import PARAMETERS_PATH

if TYPE_CHECKING:
    from stokes.api.session import Session
    from stokes.model import Node, Project

log = get_logger(__name__)
JsonMap = dict[str, Any]  # Any: JSON
Here = Callable[[Callable[[], Any]], Any]  # Any: what the action returns
"""Runs an action where commands run."""

WAIT = ParamDef(
    "wait",
    "boolean",
    required=False,
    nullable=True,
    description="Answer when it is built. Default: yes, except in the app's own server, where the "
    "result comes as a cad.done or cad.failed event.",
)


# ------------------------------------------------------------------ the commands
@command(
    "cad.build",
    primary=True,
    params=(
        ParamDef(
            "features",
            "array",
            description="The features in order, each {name, type, on, with, params}. Types and "
            f"what each mostly takes: {cad_recipe.feature_help()}. `on` names the feature (or "
            "part) it works on, default the one before; `with` the other bodies of a union, "
            "subtract or intersect. A sketch works on a body with combine: join or cut. Faces and "
            "edges are picked by rule in `where`, e.g. {'at': 'z_max', 'curve': 'circle'}. "
            "Lengths take '20 [mm]' or an expression of the parameters. cad.features lists all.",
        ),
        ParamDef(
            "parameters",
            "object",
            required=False,
            description="Named values the features use, in order: {'D': '50 [mm]', 'bore': "
            "'D / 2'}. One that exists is set.",
        ),
        ParamDef(
            "tags",
            "object",
            required=False,
            description="Boundary tags to make on the finished body, by name, each a face rule: "
            "{'inlet': {'at': 'x_min'}, 'outlet': {'at': 'x_max'}, 'walls': 'rest'}; 'rest' is "
            "every face no other tag has.",
        ),
        WAIT,
        ParamDef(
            "node_ids",
            "object",
            required=False,
            description="Reuse ids, by feature name or tags/<name> (journals).",
        ),
    ),
)
def cad_build(
    ctx: CommandContext,
    features: list[Any],  # Any: JSON features
    parameters: dict[str, Any] | None = None,  # Any: quantity text or number
    tags: dict[str, Any] | None = None,  # Any: JSON rules
    wait: bool | None = None,
    node_ids: dict[str, Any] | None = None,  # Any: JSON ids
) -> JsonMap:
    """Model a solid part, or go on with one, in one call: named parameters, then features, then
    boundary tags. Answers {ok, features: [{name, bodies, picked, ...}], bodies, tags}, volumes and
    boxes in SI. A feature that fails is taken back and named in `failed`, with the ones before it
    kept, so the rest can be sent again corrected. Each feature is an undo step."""
    session = ctx.session
    project = session.require_project()
    steps = cad_recipe.read_features(project, features)
    group = project.find(OPERATIONS_PATH)
    taken = {c.name for c in group.children} if group is not None else set()
    again = [s.name for s in steps if s.name in taken]
    if again:
        raise ValidationError(
            f"the model has a feature called {again[0]!r} already: change it with cad.update, or "
            "give the new one another name",
            details={"feature": again[0]},
        )
    known = {s.name for s in steps} | taken
    for step in steps:
        for ref in [*step.on, *step.tools]:
            if ref not in known and project.find(ref) is None:
                raise ValidationError(
                    f"feature {step.name!r} works on {ref!r}, which is neither a feature nor a "
                    "part here",
                    details={"feature": step.name, "on": ref},
                )
    rules = _tag_rules(tags)
    values = dict(parameters or {})
    ids = {str(name): str(node) for name, node in (node_ids or {}).items()}

    def work(here: Here) -> JsonMap:
        here(lambda: _set_parameters(session, values))
        return _build(session, steps, rules, here, ids)

    out = _run(session, "build", work, wait)
    # In the background each step runs as a command of its own and is journaled as one; waited for,
    # they are inside this one, which is then the record.
    ctx.journaled = "started" not in out
    if ctx.journaled:
        # Later records name the features' bodies and the tags by id, which these ids decide
        project = session.require_project()
        made = {s.name: project.find(f"{OPERATIONS_PATH}/{s.name}") for s in steps}
        made |= {f"tags/{name}": project.find(f"{TAGS_PATH}/{name}") for name in rules}
        ctx.record(node_ids={name: node.id for name, node in made.items() if node is not None})
    return out


@command(
    "cad.update",
    primary=True,
    params=(
        ParamDef(
            "parameters",
            "object",
            required=False,
            description="New values of named parameters: {'D': '60 [mm]'}.",
        ),
        ParamDef(
            "features",
            "object",
            required=False,
            description="New values of features' own parameters, by feature name: {'rim': {'size': "
            "'3 [mm]'}}.",
        ),
        WAIT,
    ),
)
def cad_update(
    ctx: CommandContext,
    parameters: dict[str, Any] | None = None,  # Any: quantity text or number
    features: dict[str, Any] | None = None,  # Any: JSON
    wait: bool | None = None,
) -> JsonMap:
    """Change dimensions of a model (one undo step), rebuild what follows them and find the boundary
    tags again on the new surface. Answers as cad.build does."""
    session = ctx.session
    commands = _changes(session.require_project(), dict(parameters or {}), dict(features or {}))
    if not commands:
        raise ValidationError("give parameters or features to change")

    def work(here: Here) -> JsonMap:
        return _update(session, commands, here)

    return _run(session, "update", work, wait)


@command("cad.recipe", mutates=False)
def cad_recipe_command(ctx: CommandContext) -> JsonMap:
    """The solid model as the recipe cad.build takes: {parameters, features, left_out}. Read it to
    see how a part is made, change it and build the variant in another project, or keep it."""
    return cad_recipe.write_recipe(ctx.session.require_project())


@command(
    "cad.features",
    mutates=False,
    params=(
        ParamDef("type", "string", required=False, description="One feature type; default all."),
    ),
)
def cad_features(ctx: CommandContext, type: str | None = None) -> JsonMap:  # noqa: A002
    """The feature types cad.build takes, and for one of them every parameter with its kind, its
    choices, its default and what it does."""
    table = cad_recipe.FEATURES
    if type is None:
        return {"features": [{"type": w, "op": f.op, "takes": f.says} for w, f in table.items()]}
    feature = table.get(type)
    if feature is None:
        raise ValidationError(f"unknown feature type {type!r}; known: {', '.join(table)}")
    params = []
    for spec in ctx.session.require_project().registry.get(feature.op).params:
        if spec.name in OPERATION_COMMON or spec.name == "tools" or spec.name in feature.preset:
            continue
        entry: JsonMap = {"name": spec.name, "kind": spec.kind, "about": spec.doc}
        if spec.dimension:
            entry["dimension"] = spec.dimension
        if spec.choices:
            entry["choices"] = list(spec.choices)
        if spec.default not in (None, [], {}, ""):
            entry["default"] = spec.default
        params.append(entry)
    return {"type": type, "op": feature.op, "takes": feature.says, "params": params}


# ------------------------------------------------------------------ building
def _build(
    session: Session,
    steps: list[cad_recipe.Step],
    rules: JsonMap,
    here: Here,
    ids: dict[str, str],
) -> JsonMap:
    from stokes.geometry.opstore import OperationStore

    store = OperationStore.of(session)
    made: list[JsonMap] = []
    for index, step in enumerate(steps):
        session.emit("cad.step", feature=step.name, index=index, count=len(steps))
        error, op = "", ""
        try:
            op = str(here(partial(_create, session, step, ids.get(step.name)))["id"])
            store.wait(op)
            node = session.require_project().get(op)
            error = str(node.meta.get("error") or "") if node.status == "failed" else ""
        except StokesError as exc:
            error = exc.message
        if error:
            if op:
                here(partial(session.execute, "operation.delete", op=op))
            return {
                **_answer(session, made, ok=False),
                "failed": step.name,
                "error": error,
                "not_built": [s.name for s in steps[index:]],
            }
        made.append(_feature(session, op))
    out = _answer(session, made, ok=True)
    if rules and out["bodies"]:
        out["tags"] = here(lambda: _tag(session, rules, [b["id"] for b in out["bodies"]], ids))
    return out


def _create(session: Session, step: cad_recipe.Step, node_id: str | None) -> JsonMap:
    params = dict(step.params)
    if step.tools:
        params["tools"] = _parts(session, step.tools)
    return dict(
        session.execute(
            "operation.create",
            type=step.op,
            name=step.name,
            inputs=_parts(session, step.on),
            params=params,
            node_id=node_id,
        )
    )


def _parts(session: Session, refs: list[str]) -> list[str]:
    """The bodies features (or parts) stand for, as they are now."""
    project = session.require_project()
    out: list[str] = []
    for ref in refs:
        op = project.find(f"{OPERATIONS_PATH}/{ref}")
        if op is None:
            out.append(project.get(ref).id)
            continue
        bodies = [str(p) for p in op.params.get("outputs") or []]
        if not bodies:
            raise OperationFailed(f"feature {ref!r} has no body to work on")
        out.extend(bodies)
    return out


def _update(session: Session, commands: list[Command], here: Here) -> JsonMap:
    from stokes.geometry.opstore import OperationStore

    store = OperationStore.of(session)  # before the change, which it has to hear of
    here(lambda: _push(session, commands))
    store.wait()
    project = session.require_project()
    ops = _operations(project)
    out = _answer(session, [_feature(session, op.id) for op in ops], ok=True)
    broken = next((op for op in ops if op.status == "failed"), None)
    if broken is not None:
        error = str(broken.meta.get("error") or "it failed")
        return {**out, "ok": False, "failed": broken.name, "error": error}
    behind = next((op for op in ops if not store.is_current(project, op)), None)
    if behind is not None:
        error = f"{behind.name} was not rebuilt for its present sizes: run it with operation.run"
        return {**out, "ok": False, "failed": behind.name, "error": error}
    out["tags"], lost = here(lambda: _tags_now(session, [b["id"] for b in out["bodies"]]))
    if lost:
        said = ", ".join(lost)
        error = (
            f"the model was rebuilt, but the faces of {said} could not be found on it: tag again"
        )
        return {**out, "ok": False, "error": error}
    return out


def _tags_now(session: Session, bodies: list[str]) -> tuple[dict[str, int], list[str]]:
    """The faces each tag holds on the bodies, and the tags the rebuild lost (the operation store
    follows them, :mod:`stokes.geometry.tagfollow`)."""
    from stokes.geometry.carry import tags_of
    from stokes.geometry.selection import load_members

    project = session.require_project()
    counts: dict[str, int] = {}
    lost: list[str] = []
    for tag in tags_of(project):
        raw = tag.params.get("members")
        for member in load_members(raw) if raw else ():
            if member.part not in bodies or member.faces is None:
                continue
            basis = project.get(member.part).params.get("basis")
            if member.basis is not None and member.basis != basis:
                lost.append(tag.name)
            counts[tag.name] = counts.get(tag.name, 0) + len(member.ids(None))
    return counts, lost


def _push(session: Session, commands: list[Command]) -> None:
    """The changes as one undo step, announced as any change of a parameter is."""
    project = session.require_project()
    session.undo.push(Composite(label="change the model", commands=commands), project)
    for cmd in commands:
        if isinstance(cmd, SetParam):
            node = project.get(cmd.node)
            session.emit("node.changed", node_id=node.id, path=node.path, param=cmd.param)


def _changes(project: Project, parameters: JsonMap, features: JsonMap) -> list[Command]:
    commands: list[Command] = []
    for name, value in parameters.items():
        node = project.find(f"{PARAMETERS_PATH}/{name}")
        if node is None:
            known = [n.name for n in project.get(PARAMETERS_PATH).children]
            raise ValidationError(
                f"there is no parameter {name!r}; the model has {', '.join(known) or 'none'}",
                details={"parameter": name},
            )
        commands.append(SetParam(node.id, "value", value))
    for name, values in features.items():
        op = project.find(f"{OPERATIONS_PATH}/{name}")
        if op is None:
            known = [n.name for n in _operations(project)]
            raise ValidationError(
                f"there is no feature {name!r}; the model has {', '.join(known) or 'none'}",
                details={"feature": name},
            )
        if not isinstance(values, dict):
            raise ValidationError(f"the changes of feature {name!r} are not an object")
        changed = dict(values)
        for key in ("entities", "path"):
            if key in changed:
                cad_recipe.lift(changed, key)
                changed[key] = changed.pop(key)  # after the dimensions it names
        for param, value in changed.items():
            project.spec_of(op).param(param.partition(".")[0])  # refused by name before any change
            commands.append(SetParam(op.id, param, value))
    return commands


def _operations(project: Project) -> list[Node]:
    from stokes.geometry.model import is_rebuildable

    group = project.find(OPERATIONS_PATH)
    return [n for n in group.walk() if is_rebuildable(n.type)] if group is not None else []


# ------------------------------------------------------------------ parameters
def _set_parameters(session: Session, values: JsonMap) -> None:
    for name, given in values.items():
        project = session.require_project()
        value, dimension, about = given, None, ""
        if isinstance(given, dict):
            value = given.get("value")
            dimension, about = given.get("dimension"), str(given.get("description") or "")
        if project.find(f"{PARAMETERS_PATH}/{name}") is not None:
            session.execute("parameter.assign", values={name: value})
            continue
        session.execute(
            "parameter.define",
            name=name,
            value=value,
            description=about,
            **({} if dimension is None else {"dimension": dimension}),
        )


# ------------------------------------------------------------------ tags
def _tag_rules(tags: Any) -> JsonMap:  # Any: JSON
    from stokes.geometry.pick_rules import validate_rule

    out: JsonMap = {}
    for name, rule in (tags or {}).items():
        out[str(name)] = "rest" if rule == "rest" else validate_rule(rule, "faces")
        if not out[str(name)]:
            raise ValidationError(f"tag {name!r} needs a face rule, or 'rest'")
    if sum(1 for rule in out.values() if rule == "rest") > 1:
        raise ValidationError("only one tag can be the rest of the faces")
    return out


def _tag(
    session: Session, rules: JsonMap, bodies: list[str], node_ids: dict[str, str]
) -> dict[str, int]:
    """Make each tag on the finished bodies; the number of faces it holds. A face two rules pick
    goes to the first, as a wall is what is left when the openings are named."""
    from stokes.geometry.mesh_facts import mesh_facts
    from stokes.geometry.pick_rules import describe, pick_faces
    from stokes.geometry.store import GeometryStore

    store = GeometryStore.of(session)
    facts = {part: mesh_facts(mesh) for part in bodies if (mesh := store.mesh(part)) is not None}
    taken: dict[str, set[int]] = {part: set() for part in facts}
    counts: dict[str, int] = {}
    ordered = sorted(rules.items(), key=lambda item: item[1] == "rest")
    for name, rule in ordered:
        members = []
        for part, faces in facts.items():
            ids = [f.id for f in faces] if rule == "rest" else pick_faces(rule, faces)
            free = [i for i in ids if i not in taken[part]]
            taken[part].update(free)
            if free:
                members.append({"part": part, "faces": free})
        if not members:
            what = "the rest" if rule == "rest" else describe(rule, "faces")
            raise ValidationError(f"tag {name!r} would hold no face ({what})")
        node_id = node_ids.get(f"tags/{name}")
        session.execute("tag.create", name=name, members=members, node_id=node_id)
        counts[name] = sum(len(m["faces"]) for m in members)
    return counts


# ------------------------------------------------------------------ answering
def _feature(session: Session, op_id: str) -> JsonMap:
    info = session.execute("operation.info", op=op_id)
    report = info.get("report") or {}
    out: JsonMap = {
        "name": info["name"],
        "id": info["id"],
        "op": info["type"],
        "status": info["status"],
        "bodies": [_body(session, str(p)) for p in info["outputs"]],
    }
    if report.get("picked"):
        out["picked"] = report["picked"]
    if (info.get("run") or {}).get("warnings"):
        out["warnings"] = info["run"]["warnings"]
    return out


def _body(session: Session, part: str) -> JsonMap:
    node = session.require_project().get(part)
    out: JsonMap = {"id": node.id, "path": node.path}
    try:
        measured = session.execute("geometry.measure", part=part)
    except StokesError:
        return out  # no mesh yet: the body is there, its numbers are not
    box = node.params.get("bbox")
    out |= {"volume": measured.get("volume"), "area": measured.get("area")}
    out |= {"faces": node.params.get("faces")}
    if isinstance(box, list | tuple) and len(box) == 6:
        out["box"] = {"min": list(box[:3]), "max": list(box[3:])}
    return out


def _answer(session: Session, made: list[JsonMap], *, ok: bool) -> JsonMap:
    """What was made, and the bodies the model has now: those no later feature replaced."""
    project = session.require_project()
    bodies = []
    for feature in made:
        for body in feature["bodies"]:
            node = project.find(body["id"])
            if node is not None and node.params.get("visible") is not False:
                bodies.append(body)
    return {"ok": ok, "features": made, "bodies": bodies, "parameters": _values(project)}


def _values(project: Project) -> JsonMap:
    group = project.find(PARAMETERS_PATH)
    out: JsonMap = {}
    for node in group.children if group is not None else ():
        value = node.params.get("value")
        if isinstance(value, QuantityValue):
            out[node.name] = {"value": value.value, "unit": value.unit, "expr": value.expr}
    return out


# ------------------------------------------------------------------ waiting, or not
def _run(
    session: Session, what: str, work: Callable[[Here], JsonMap], wait: bool | None
) -> JsonMap:
    """Do ``work`` now, or on a thread that reports with an event (the module's docstring)."""
    from stokes.api.caller import acting_as
    from stokes.geometry.store import GeometryStore

    geometry = GeometryStore.of(session)
    blocked = geometry.blocks_session()
    if wait and blocked:
        raise ValidationError(
            "wait=true would block the server: leave it out and follow cad.done or cad.failed"
        )
    if wait or (wait is None and not blocked):
        return work(lambda action: action())
    caller, project = session.caller, session.project
    never = threading.Event()

    def here(action: Callable[[], Any]) -> Any:  # Any: what the action returns
        def checked() -> Any:  # Any: as above
            if session.project is not project:
                raise OperationFailed("the project was closed")
            with acting_as(caller):
                return action()

        return geometry.on_session_thread(checked, never)

    def run() -> None:
        try:
            out = work(here)
            session.emit("cad.done" if out.get("ok") else "cad.failed", what=what, result=out)
        except StokesError as exc:
            session.emit("cad.failed", what=what, error=exc.message, code=exc.code)
        except Exception:
            log.exception("a cad command failed")
            session.emit(
                "cad.failed", what=what, error="it failed unexpectedly; the log has the details"
            )

    threading.Thread(target=run, name=f"stokes-cad-{what}", daemon=True).start()
    return {"started": True, "follow": ["cad.done", "cad.failed"]}
