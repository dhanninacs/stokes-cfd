"""`run.diagnose` and `solve.relaxation`: why a run went wrong, and the factors that steady it.

`run.diagnose` says in plain words why a run diverged or stopped short and answers the changes that
help as ready arguments of `solve.configure`, so a client applies one with a press and the user's
undo takes it back; it changes nothing itself. `solve.relaxation` answers the under-relaxation
factors this set-up reads with the engine's own value of each, for a form's placeholders.

The judging is `stokes.run.diagnose` (pure) and the engines' own factors are
`stokes.compile.relaxation`. Headless.
"""

from __future__ import annotations

from typing import Any

from stokes.api.registry import CommandContext, ParamDef, command
from stokes.errors import StokesError

#: How much of the log's end is searched for what the solver said.
LOG_LINES = 200


def _factors(ctx: CommandContext) -> tuple[dict[str, float], dict[str, float]]:
    """`(the engine's own, the ones in use)`: the user's factor where one is set."""
    from stokes.api.commands.run import _mesh_status
    from stokes.compile.relaxation import defaults
    from stokes.compile.snapshot import NON_ORTHO_LIMIT
    from stokes.engines.catalogue import SPECIES_ENGINE
    from stokes.engines.model import SETTINGS_PATH
    from stokes.run.snapshot import _mesh_non_ortho

    node = ctx.session.require_project().find(SETTINGS_PATH)
    if node is None:
        return {}, {}
    params = node.params
    engine = str(params.get("engine") or "")
    own = defaults(
        engine,
        turbulent=str(params.get("turbulence") or "laminar") != "laminar",
        energy=bool(params.get("energy")) or engine == SPECIES_ENGINE,
        transient=bool(params.get("transient")),
        non_orthogonal=_mesh_non_ortho(_mesh_status(ctx)) > NON_ORTHO_LIMIT,
    )
    used = {
        name: value if params.get(name) is None else float(params[name])
        for name, value in own.items()
    }
    return own, used


@command("solve.relaxation", params=(), mutates=False)
def solve_relaxation(ctx: CommandContext) -> dict[str, Any]:  # Any: JSON
    """The under-relaxation factors this set-up reads: `{factors: [{name, default, value}]}`.

    ``default`` is what the engine writes when the factor is left empty (1 is not relaxed) and
    ``value`` the user's own, or null. Empty for a transient run, which relaxes nothing. Set one
    with `solve.configure values={"relax_velocity": 0.5}`.
    """
    from stokes.engines.model import SETTINGS_PATH

    own, _used = _factors(ctx)
    node = ctx.session.require_project().find(SETTINGS_PATH)
    return {
        "factors": [
            {
                "name": name,
                "default": value,
                "value": None if node is None else node.params.get(name),
            }
            for name, value in own.items()
        ]
    }


def _log_tail(ctx: CommandContext, run_id: str) -> list[str]:
    """The end of the run's log, or nothing when its host cannot be asked."""
    from stokes.api.commands.run import run_log

    try:
        return [str(line) for line in run_log(ctx, run_id, LOG_LINES)["lines"]]
    except StokesError:
        return []


@command(
    "run.diagnose",
    params=(
        ParamDef("run", "string", required=False, description="The run; default: the current one."),
    ),
    mutates=False,
)
def run_diagnose(ctx: CommandContext, run: str | None = None) -> dict[str, Any]:  # Any: JSON
    """Why a run diverged, failed or stopped short, and what to change.

    Answers `{run, loading, cause, diverged, message, evidence, fixes}`: `cause` is `diverged`,
    `iteration_limit`, `failed` or `none`, `evidence` what it was judged from, and each fix `{id,
    label, detail, configure}` with `configure` the `values` of one `solve.configure` (or null:
    `check_mesh` is something to look at). `loading: true` means the run's history is still being
    read back from its host: ask again. Fixes are for a run of the model only; an imported case
    keeps its own dictionaries.
    """
    from stokes.run import diagnose
    from stokes.run.errors import RunNotFound
    from stokes.run.records import EXTERNAL_ENGINE

    store = _store(ctx)
    found = store.record(run)
    if found is None:
        raise RunNotFound(f"no run {run or '(current)'}")
    history = store.residuals(found.id)
    if history["loading"]:
        # A reopened run's history is on its way from the host: judged without it, a run that blew
        # up was told to go on for longer (measured).
        waiting = {"cause": "none", "diverged": False, "message": "", "evidence": []}
        return {"run": found.id, "loading": True, **waiting, "fixes": []}
    names = list(history["fields"])
    local = history["continuity"].get("local")
    blocks = [
        {
            "residuals": {name: history["fields"][name][i] for name in names},
            "continuity": {"local": local[i] if local else None},
        }
        for i in range(len(history["iterations"]))
    ]
    judged = found.state in ("failed", "done_unconverged") and not found.stopped
    verdict = diagnose.diagnose(
        transient=found.transient,
        state=found.state if judged else "done",
        error=found.error,
        blocks=blocks,
        lines=_log_tail(ctx, found.id) if judged else [],
    )
    ours = found.engine != EXTERNAL_ENGINE and found.kind != "mesh"
    fixes = _fixes(ctx, verdict) if ours else []
    return {"run": found.id, "loading": False, **verdict, "fixes": fixes}


def _store(ctx: CommandContext) -> Any:  # Any: RunStore (run.py owns its construction)
    from stokes.api.commands.run import _store as run_store

    return run_store(ctx)


def _fixes(ctx: CommandContext, verdict: dict[str, Any]) -> list[dict[str, Any]]:  # Any: JSON
    """What helps for this verdict, the most likely first."""
    from stokes.engines.model import SETTINGS_PATH
    from stokes.run import diagnose

    node = ctx.session.require_project().find(SETTINGS_PATH)
    if node is None:
        return []
    params = node.params
    if verdict["cause"] == diagnose.SHORT and not params.get("transient"):
        more = 2 * int(params.get("iterations") or 500)
        return [
            _fix(
                "more_iterations",
                f"Allow {more} iterations",
                "Then press Resume: the run goes on from where it stopped.",
                {"iterations": more},
            )
        ]
    if not verdict["diverged"]:
        return []
    out: list[dict[str, Any]] = []
    if params.get("transient"):
        step = _seconds(params.get("delta_t"))
        if step is not None:
            half = float(f"{step / 2:.6g}")
            out.append(
                _fix(
                    "smaller_time_step",
                    f"Time step {half:g} s",
                    "Half the time step: each step changes less, and the run takes twice as many.",
                    {"delta_t": half},
                )
            )
    else:
        _own, used = _factors(ctx)
        smaller = diagnose.smaller_factors(used)
        if smaller:
            words = ", ".join(f"{_WORDS[name]} {value:g}" for name, value in smaller.items())
            out.append(
                _fix(
                    "smaller_relaxation",
                    "Use smaller relaxation",
                    f"Sets {words}. Each iteration changes less, so it is steadier and slower.",
                    dict(smaller),
                )
            )
    out.append(_mesh_fix(ctx))
    return out


_WORDS = {
    "relax_pressure": "pressure",
    "relax_velocity": "velocity",
    "relax_turbulence": "turbulence",
    "relax_energy": "energy",
}


def _fix(
    name: str, label: str, detail: str, configure: dict[str, Any] | None
) -> dict[str, Any]:  # Any: JSON
    return {"id": name, "label": label, "detail": detail, "configure": configure}


def _mesh_fix(ctx: CommandContext) -> dict[str, Any]:  # Any: JSON
    """Look at the mesh, saying what its worst measure is."""
    from stokes.api.commands.run import _mesh_status
    from stokes.mesh.grade import POOR, grades

    graded = grades(dict(_mesh_status(ctx).get("quality") or {}))
    poor = [str(m["label"]).lower() for m in graded["metrics"] if m["grade"] == POOR]
    detail = (
        f"The mesh's {' and '.join(poor)} is poor, a common cause."
        if poor
        else "Poor cells are a common cause; this mesh has none that stand out."
    )
    return _fix("check_mesh", "Check mesh quality", detail, None)


def _seconds(raw: Any) -> float | None:  # Any: a stored quantity or number
    from stokes.run.snapshot import _number

    try:
        value = float(_number(raw))
    except (StokesError, TypeError, ValueError):
        return None
    return value if value > 0 else None
