"""``fast.*`` commands: the GPU preview of the case (ADR-0047).

``fast.start`` reads the case (the fluid's implicit field, its inlets, outlets and walls, the
material) and starts the lattice on the host's GPU; ``fast.configure`` changes the fidelity or the
plane shown; ``fast.status`` reports; ``fast.stop`` ends it. While it runs, model edits re-read the
case on their own, ``fast.frame`` arrives up to ten times a second, and the plane's mesh and
values are served at ``/api/fast/slice`` and ``/api/fast/field``. None of these changes the
model, so none is journaled as an edit; a preview is not a result, and nothing here writes a run.
"""

from __future__ import annotations

import threading
from typing import Any

from stokes.api.registry import CommandContext, ParamDef, command
from stokes.fast.grid import FIDELITY_DEFAULT

FIDELITY = ParamDef(
    "fidelity",
    "integer",
    required=False,
    description="1 (coarsest, quickest) to 5 (finest): cells across the fluid's smallest side "
    "(24, 32, 48, 64, 96).",
)
AXIS = ParamDef(
    "axis",
    "integer",
    required=False,
    description="The shown plane's normal: 0 (x), 1 (y), 2 (z), or -1 for the automatic plane "
    "(the mid-plane normal to the fluid box's shortest side, the default).",
)
OFFSET = ParamDef(
    "offset",
    "any",
    required=False,
    description='Where the shown plane cuts its axis: a length such as "2 [mm]", or a bare number '
    "number of metres. Default: the middle of the fluid.",
)
TURBULENCE = ParamDef(
    "turbulence",
    "string",
    required=False,
    description="The turbulence model of the preview: auto (the default) follows the model the "
    "solve is set to (laminar: a laminar lattice; any RANS model: spalart_allmaras with the wall "
    "model, the status naming both; LES: its closure; with none set, shear_improved up to a cell "
    "Reynolds number of 30 and smagorinsky above), or one chosen by hand, which wins: "
    "smagorinsky, shear_improved, wale, vreman (the last two give a laminar shear no eddy "
    "viscosity) or spalart_allmaras (the one-equation RANS model, solved on the lattice's cells). "
    "A laminar lattice stays laminar whatever is chosen.",
)
WALL_MODEL = ParamDef(
    "wall_model",
    "string",
    required=False,
    description="The turbulent preview's wall model: auto (the default) and spalding give every "
    "wall cell of a turbulent preview Spalding's wall function (one formula from the viscous "
    "sublayer through the log layer); auto drops it if the run goes unstable, spalding does "
    "not. Off keeps the walls as they are. A laminar preview resolves its walls and never "
    "takes it.",
)
WARM_START = ParamDef(
    "warm_start",
    "boolean",
    required=False,
    description="Start a fine lattice from a coarser one's solution (default true): a run at "
    "fidelity 4 or 5 first settles at fidelity 2, and a fidelity raised while running keeps the "
    "flow. False starts every lattice from rest.",
)
STORAGE = ParamDef(
    "storage",
    "string",
    required=False,
    description="How the lattice keeps its populations: f32 (the default) or f16, half precision "
    "scaled for the lattice, which halves their memory so a finer lattice fits (arithmetic stays "
    "32-bit). A GPU without 16-bit shader storage runs f32 and says so.",
)

DEVICE = ParamDef(
    "device",
    "string",
    required=False,
    description="The hardware the preview runs on: gpu (the default, the best hardware GPU), cpu "
    "(the same shaders on the processor, through the system's software adapter: WARP on Windows, "
    "Mesa's lavapipe on Linux; about a hundredth of a discrete GPU's speed, so keep the fidelity "
    "low), or one adapter's id from fast.check's devices.",
)

BACKEND = ParamDef(
    "backend",
    "string",
    required=False,
    description="Where Confirm solves: auto (the default: the GPU when a Python with CuPy and "
    "nvmath-python is named by STOKES_CONFIRM_GPU_PYTHON, else the CPU), gpu or cpu. The CPU takes "
    "small lattices only (about 150,000 unknowns).",
)
CANCEL = ParamDef(
    "cancel",
    "boolean",
    required=False,
    description="Stop a running Confirm instead of starting one.",
)

_PROBE = threading.Lock()
_available: dict[str, Any] | None = None  # Any: JSON; the adapter probe, once per process


@command("fast.check", params=(), requires_project=False, mutates=False)
def fast_check(ctx: CommandContext) -> dict[str, Any]:  # Any: JSON
    """Whether this computer can run Fast mode, and on what: ``adapter`` is the GPU a run takes by
    default, ``devices`` every adapter a run may ask for (GPUs first, then the CPU), ``default``
    the device a client should offer first (``gpu``, or ``cpu`` on a computer without a usable
    GPU, where ``gpu_error`` says why). Asked once per process (opening an adapter takes about a
    second)."""
    with _PROBE:
        found = _adapters()
    return {**found, "confirm": _confirm_check(ctx)}


def _confirm_check(ctx: CommandContext) -> dict[str, Any]:  # Any: JSON
    """Where Confirm can solve (ADR-0050), asked fresh: the GPU once a Python is set up for it."""
    from stokes.api.fast_state import configured_gpu_python
    from stokes.fast.confirm import CPU_MAX_UNKNOWNS, GPU_MAX_UNKNOWNS, gpu_python

    python = gpu_python(configured_gpu_python(ctx.session))
    return {"gpu": python is not None, "cpu_max": CPU_MAX_UNKNOWNS, "gpu_max": GPU_MAX_UNKNOWNS}


def _adapters() -> dict[str, Any]:  # Any: JSON
    """The adapter probe, once per process (opening an adapter takes about a second)."""
    global _available  # noqa: PLW0603 - the probe's answer does not change while the process runs
    from stokes.errors import StokesError
    from stokes.fast.device import list_adapters, open_device

    if _available is None:
        try:
            devices = list_adapters()
        except StokesError as exc:
            _available = {"available": False, "error": exc.to_dict()}
            return dict(_available)
        listed = [d.to_json() for d in devices]
        try:
            device, info = open_device()
            device.destroy()
            _available = {
                "available": True,
                "adapter": info.to_json(),
                "devices": listed,
                "default": "gpu",
            }
        except StokesError as exc:
            if any(d.software for d in devices):
                _available = {
                    "available": True,
                    "devices": listed,
                    "default": "cpu",
                    "gpu_error": exc.to_dict(),
                }
            else:
                _available = {"available": False, "devices": listed, "error": exc.to_dict()}
    return dict(_available)


@command(
    "fast.start",
    params=(FIDELITY, AXIS, OFFSET, TURBULENCE, WARM_START, STORAGE, WALL_MODEL, DEVICE),
    mutates=False,
)
def fast_start(
    ctx: CommandContext,
    fidelity: int | None = None,
    axis: int | None = None,
    offset: Any = None,  # Any: a number of metres or a length's text
    turbulence: str | None = None,
    warm_start: bool | None = None,
    storage: str | None = None,
    wall_model: str | None = None,
    device: str | None = None,
) -> dict[str, Any]:  # Any: JSON
    """Start the preview of the project's case on the GPU (or the hardware asked for): one per
    session; a second one restarts."""
    from stokes.api.fast_inputs import offset_metres
    from stokes.api.fast_state import fast_of

    return fast_of(ctx.session).start(
        fidelity or FIDELITY_DEFAULT,
        axis,
        offset_metres(offset),
        turbulence,
        warm_start=warm_start is not False,
        storage=storage or "f32",
        wall_model=wall_model,
        device=device or "gpu",
    )


@command("fast.configure", params=(FIDELITY, AXIS, OFFSET, TURBULENCE, WALL_MODEL), mutates=False)
def fast_configure(
    ctx: CommandContext,
    fidelity: int | None = None,
    axis: int | None = None,
    offset: Any = None,  # Any: a number of metres or a length's text
    turbulence: str | None = None,
    wall_model: str | None = None,
) -> dict[str, Any]:  # Any: JSON
    """Change the running preview's fidelity (a new grid) or the plane it shows."""
    from stokes.api.fast_inputs import offset_metres
    from stokes.api.fast_state import fast_of

    service = fast_of(ctx.session)
    service.configure(fidelity, axis, offset_metres(offset), turbulence, wall_model)
    return service.status()


@command("fast.confirm", params=(BACKEND, CANCEL), mutates=False)
def fast_confirm(
    ctx: CommandContext, backend: str | None = None, cancel: bool | None = None
) -> dict[str, Any]:  # Any: JSON
    """Confirm the running preview (ADR-0050): solve the steady laminar flow, and the temperature
    when the case has it, by finite volumes on the preview's own cells, to convergence. It runs in
    the background; ``fast.confirm`` events report each step and the result, which ``fast.status``
    keeps under ``confirm``: the Streams table's figures, each body's hottest and coldest cell, and
    the preview's difference from each figure. A preview is not a result: neither is this, and
    nothing here writes a run."""
    from stokes.api.fast_state import fast_of

    service = fast_of(ctx.session)
    if cancel:
        return {"stopped": service.cancel_confirm()}
    return service.confirm(backend or "auto")


@command("fast.status", params=(), requires_project=False, mutates=False)
def fast_status(ctx: CommandContext) -> dict[str, Any]:  # Any: JSON
    """The preview's state (off, starting, running, stopped, failed), its grid, its last frame."""
    from stokes.api.fast_state import fast_of

    return fast_of(ctx.session).status()


@command("fast.stop", params=(), requires_project=False, mutates=False)
def fast_stop(ctx: CommandContext) -> dict[str, Any]:  # Any: JSON
    """Stop the preview and free the GPU; nothing happens when none is running."""
    from stokes.api.fast_state import fast_of

    return {"stopped": fast_of(ctx.session).stop()}
