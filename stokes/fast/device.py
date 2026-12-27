"""The GPU side of Fast mode (ADR-0047 decision 1): the only module that imports ``wgpu``.

``open_device`` opens the hardware a run asks for: the best hardware GPU (Vulkan, Direct3D 12 or
Metal) by default, the CPU through the system's software adapter, or one adapter by id
(``list_adapters``). ``Lattice`` owns the buffers of one
grid and runs the shaders of ``stokes.fast.wgsl`` and ``stokes.fast.kernel``. Every method blocks
until the GPU has finished what it asked for, so it is called from the Fast runner's thread only,
never the server's.

The populations are one buffer, read and written in place (``stokes.fast.inplace``), in f32 or in
16 bits. A batch of steps is one compute pass that reads its params from a buffer written before
it, so what changes with every step (its parity, and the seed of a 16-bit store's rounding)
comes from a table of step numbers the step's bind group reads at a dynamic offset.

The module is longer than most because ``wgpu`` may be imported nowhere else: every buffer,
pipeline and bind group of a grid is made, used and destroyed here.
"""

from __future__ import annotations

import os
import struct
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray

from stokes.fast.errors import FastInvalid, FastUnavailable
from stokes.fast.grid import Grid
from stokes.fast.kernel import step_shader
from stokes.fast.lattice import KAPPA, SA_CHI_IN, SPALDING_B, Q, Scaling
from stokes.fast.ports import zone_base
from stokes.fast.sa import distance_shader, sa_shader
from stokes.fast.wgsl import (
    CLOCK_STEPS,
    PARAM_WORDS,
    REACT_WORDS,
    classify_shader,
    compile_field,
    gather_shader,
    population_bytes,
    prolong_shader,
    rescale_shader,
    slice_shader,
    thermal_shader,
)

#: Set to anything but 0 to switch Fast mode off (a shared machine, a driver that misbehaves):
#: every ``fast.*`` command then answers ``fast.unavailable``, as on a computer with no GPU.
DISABLE_ENV = "STOKES_FAST_DISABLE"
#: Set to 1 to let wgpu offer a Vulkan driver that is not conformant, which it hides by default.
#: **WSL needs it for its GPU**: there the only Vulkan route to the real GPU is Mesa's Dozen
#: (``dzn``, Vulkan on Direct3D 12), which Mesa itself calls "testing use only". Off by default,
#: so a conformant driver is never passed over for it; set it only where Dozen is the way in.
NONCONFORMANT_ENV = "STOKES_FAST_ALLOW_NONCONFORMANT"
#: Whether this process already asked wgpu for them; wgpu takes the ask only once.
_NONCONFORMANT_ASKED: set[bool] = set()
#: Workgroup size of the cell-wise shaders, and the most workgroups along one dispatch axis.
GROUP = 64
MAX_GROUPS = 65535
#: Interpolated (Bouzidi) walls; 0 is half-way bounce-back.
WALLS_INTERPOLATED = 1


#: The hardware a run asks for (``fast.start``'s ``device``): the best hardware GPU (the default),
#: the CPU, or one adapter by the ``id`` ``list_adapters`` gives it. **The CPU runs the same
#: shaders** through the operating system's software adapter (Windows: WARP, the Direct3D 12 one;
#: Linux: Mesa's lavapipe, package ``mesa-vulkan-drivers``), so its answers are the GPU's; it is
#: about 45 MLUPS on 24 threads against 4,500 on an RTX 4000 Ada (measured 2026-11-26,
#: ADR-0047 addendum 9).
GPU = "gpu"
CPU = "cpu"


@dataclass(frozen=True)
class AdapterInfo:
    name: str
    backend: str
    kind: str
    max_binding: int
    f16: bool = False
    """Whether shaders may store half-precision numbers (the ``shader-f16`` feature)."""
    id: str = ""
    """``backend:name``, what ``fast.start``'s ``device`` takes to ask for this adapter."""

    @property
    def software(self) -> bool:
        """A CPU running the shaders (WARP, lavapipe), not a GPU."""
        return "cpu" in self.kind.lower()

    def to_json(self) -> dict[str, Any]:  # Any: JSON
        return {
            "id": self.id,
            "name": self.name,
            "backend": self.backend,
            "kind": self.kind,
            "max_binding": self.max_binding,
            "f16": self.f16,
            "software": self.software,
        }


def _wgpu() -> Any:  # Any: the wgpu module
    """wgpu, once Fast mode is allowed here and the package is installed."""
    if os.environ.get(DISABLE_ENV, "").strip() not in ("", "0"):
        raise FastUnavailable(
            f"Fast mode is switched off on this computer ({DISABLE_ENV} is set)",
            details={"reason": "disabled"},
        )
    try:
        import wgpu
    except ImportError as exc:
        raise FastUnavailable(
            "Fast mode needs the wgpu package: install Stokes with the 'fast' extra",
            details={"reason": "no_package"},
        ) from exc
    if os.environ.get(NONCONFORMANT_ENV, "").strip() not in ("", "0"):
        _allow_nonconformant()
    return wgpu


def _describe(adapter: Any) -> AdapterInfo:  # Any: a wgpu GPUAdapter
    info = adapter.info
    name = str(info.get("device", "")).strip()
    backend = str(info.get("backend_type", ""))
    return AdapterInfo(
        name=name,
        backend=backend,
        kind=str(info.get("adapter_type", "")),
        max_binding=int(adapter.limits["max-storage-buffer-binding-size"]),
        f16="shader-f16" in adapter.features,
        id=f"{backend}:{name}",
    )


def _computes(adapter: Any) -> bool:  # Any: a wgpu GPUAdapter
    return int(adapter.limits.get("max-compute-invocations-per-workgroup", 0)) >= GROUP


def _usable_adapters(wgpu: Any) -> list[Any]:  # Any: the wgpu module and its adapters
    """Every adapter that runs compute shaders, one per ``id`` (Direct3D 12 lists a GPU twice)."""
    try:
        found = wgpu.gpu.enumerate_adapters_sync()
    except Exception as exc:  # wgpu raises its own error types for a missing driver
        raise FastUnavailable(
            f"the adapters could not be listed: {exc}", details={"reason": "no_adapter"}
        ) from exc
    seen: set[str] = set()
    out: list[Any] = []  # Any: wgpu adapters
    for adapter in found:
        key = _describe(adapter).id
        if key in seen or not _computes(adapter):
            continue
        seen.add(key)
        out.append(adapter)
    return out


#: The order backends are offered in when one device is reached through several: wgpu's native
#: routes first; OpenGL (compute through a downlevel path) only for a device with no other.
_BACKEND_RANK = {"Vulkan": 0, "Metal": 0, "D3D12": 1}


#: Seconds a read from the GPU may wait for the work queued before it. A healthy read takes
#: milliseconds (the slowest, a step batch's ``finish``, well under a second); a GPU that another
#: program holds can leave it waiting for twenty minutes and more (measured 2026-12-20: a Fast test
#: stalled 21 minutes in a read while other work filled the card), and wgpu's own ``read_buffer``
#: waits for ever. Past this the read fails, and the run with it, instead of hanging its thread.
READ_TIMEOUT = 120.0


def read_buffer(
    device: Any, buffer: Any, offset: int = 0, size: int | None = None
) -> memoryview:  # Any: wgpu objects
    """``device.queue.read_buffer(buffer, offset, size)``, but waiting at most
    :data:`READ_TIMEOUT` for the GPU; ``FastUnavailable`` (reason ``gpu_stalled``) after that.

    The same steps as wgpu's own: copy into a mappable buffer, map it, copy the bytes out."""
    wgpu = _wgpu()
    length = buffer.size - offset if not size else int(size)
    staging = device.create_buffer(
        size=length, usage=wgpu.BufferUsage.COPY_DST | wgpu.BufferUsage.MAP_READ
    )
    try:
        encoder = device.create_command_encoder()
        encoder.copy_buffer_to_buffer(buffer, offset, staging, 0, length)
        device.queue.submit([encoder.finish()])
        promise = staging.map_async(wgpu.MapMode.READ)
        # wgpu-native resolves the promise from its per-device poll thread and sets this event;
        # `sync_wait` waits on it with no limit. Without the event (another backend), wait as wgpu
        # does.
        settled = getattr(promise, "_thread_event", None)
        if settled is not None and not settled.wait(READ_TIMEOUT):
            raise FastUnavailable(
                f"the GPU did not answer within {READ_TIMEOUT:.0f} s; another program may be "
                "using it. The preview stopped",
                details={"reason": "gpu_stalled", "seconds": READ_TIMEOUT},
            )
        promise.sync_wait()
        data: memoryview = staging.read_mapped()
        return data
    finally:
        staging.destroy()


def list_adapters() -> list[AdapterInfo]:
    """The adapters a run may ask for by ``id``, one per device (the best backend that reaches it):
    the GPUs first, then the CPU's software one."""
    described = sorted(
        (_describe(a) for a in _usable_adapters(_wgpu())),
        key=lambda a: (a.software, _BACKEND_RANK.get(a.backend, 2)),
    )
    native = any(a.backend in _BACKEND_RANK for a in described)
    out: list[AdapterInfo] = []
    for adapter in described:
        if native and adapter.backend not in _BACKEND_RANK:
            continue
        if any(seen.name == adapter.name for seen in out):
            continue
        out.append(adapter)
    return out


def open_device(device: str = GPU) -> tuple[Any, AdapterInfo]:  # Any: a wgpu GPUDevice
    """A device on the hardware asked for (``GPU``, ``CPU`` or an adapter's ``id``), or
    ``FastUnavailable`` saying why there is none."""
    wgpu = _wgpu()
    if device == GPU:
        try:
            adapter = wgpu.gpu.request_adapter_sync(power_preference="high-performance")
        except Exception as exc:  # wgpu raises its own error types for a missing driver
            raise FastUnavailable(
                f"no GPU adapter could be opened: {exc}", details={"reason": "no_adapter"}
            ) from exc
        if adapter is None or _describe(adapter).software:
            raise FastUnavailable(
                "this computer has no GPU that Fast mode can use; choose the CPU (Hardware) to "
                "run the preview there, more slowly",
                details={"reason": "no_gpu"},
            )
    elif device == CPU:
        software = [a for a in _usable_adapters(wgpu) if _describe(a).software]
        if not software:
            raise FastUnavailable(
                "this computer offers no CPU adapter for Fast mode (Windows has WARP built in; on "
                "Linux install Mesa's lavapipe, package mesa-vulkan-drivers)",
                details={"reason": "no_cpu_adapter"},
            )
        adapter = software[0]
    else:
        usable = _usable_adapters(wgpu)
        matched = [a for a in usable if _describe(a).id == device]
        if not matched:
            raise FastInvalid(
                f"the device is {GPU!r}, {CPU!r} or one of "
                f"{[_describe(a).id for a in usable]}; got {device!r}",
                details={"device": device},
            )
        adapter = matched[0]
    info = adapter.info
    limits = adapter.limits
    # **A GPU reached through an OpenGL driver may have no compute shaders** (WSL's d3d12 OpenGL
    # driver, measured: every compute limit is 0). Every Fast kernel is one, so it is refused here
    # by name instead of failing at the first pipeline with wgpu's "Downlevel flags" error.
    if int(limits.get("max-compute-invocations-per-workgroup", 0)) < GROUP:
        raise FastUnavailable(
            f"the GPU adapter ({info.get('device', '')}, {info.get('backend_type', '')}) cannot "
            "run compute shaders, which Fast mode needs; use a Vulkan, Direct3D 12 or Metal driver",
            details={"reason": "no_compute", "adapter": str(info.get("device", ""))},
        )
    binding = int(limits["max-storage-buffer-binding-size"])
    described = _describe(adapter)
    opened = adapter.request_device_sync(
        required_features=["shader-f16"] if described.f16 else [],
        required_limits={
            "max-storage-buffer-binding-size": binding,
            "max-buffer-size": int(limits["max-buffer-size"]),
            "max-storage-buffers-per-shader-stage": max(
                8, int(limits["max-storage-buffers-per-shader-stage"])
            ),
        },
    )
    return opened, described


def _allow_nonconformant() -> None:
    """Ask wgpu-native's instance to offer non-conformant adapters (`NONCONFORMANT_ENV`).

    It must run before wgpu makes its instance, which it does at the first adapter request, and
    wgpu refuses it afterwards ("Instance already exists"), so it runs once per process.
    """
    if _NONCONFORMANT_ASKED:
        return
    _NONCONFORMANT_ASKED.add(True)
    try:
        from wgpu.backends.wgpu_native import extras

        extras.set_instance_extras(flags=["Default", "AllowUnderlyingNoncompliantAdapter"])
    except Exception as exc:  # an older wgpu without the flag: say so rather than ignore the ask
        raise FastUnavailable(
            f"{NONCONFORMANT_ENV} is set, but this wgpu cannot offer non-conformant "
            f"adapters: {exc}",
            details={"reason": "no_adapter"},
        ) from exc


def params_bytes(
    grid: Grid,
    scaling: Scaling,
    walls: int,
    ports: int,
    init: bool = False,
    axis: int = 2,
    plane: int = 0,
    guard: bool = True,
    ramp: float = 1.0,
    smag: float = 0.0,
    closure: int = 0,
    ema: float = 0.0,
    zones: int = 1,
    thermal: bool = False,
    start: bool = False,
    wall: bool = False,
    react: bool = False,
    scalar_steps: int = 1,
) -> bytes:
    """The ``Params`` block of ``stokes.fast.wgsl``: lengths in mm, as the field has them.
    ``init`` is a classification that starts every cell at rest; ``start`` a step that builds the
    populations from the cells' velocities (``Lattice.prolong``); ``wall`` the wall function
    (every wall cell takes it), off by default. ``react``'s word is the scalar's steps in a
    lattice step (``Scaling.scalar_steps``) when the case reacts, 0 when it does not."""
    return struct.pack(
        "<4I2f2I4f4I2fIf4IIIff",
        grid.nx,
        grid.ny,
        grid.nz,
        grid.cells,
        scaling.omega_plus,
        scaling.omega_minus,
        walls,
        ports,
        grid.origin[0] * 1e3,
        grid.origin[1] * 1e3,
        grid.origin[2] * 1e3,
        grid.dx * 1e3,
        2 if start else (1 if init else 0),
        axis,
        plane,
        1 if guard else 0,
        ramp,
        smag,
        closure,
        ema,
        zone_base(ports),
        zones,
        1 if thermal else 0,
        0,
        1 if wall else 0,
        max(int(scalar_steps), 1) if react else 0,
        KAPPA,
        SPALDING_B,
    )


class Lattice:
    """The populations, flags and port tables of one grid, and the shaders that work on them.
    ``storage`` is how a population is kept: ``f32``, or ``f16`` (half the memory; the device
    must have the ``shader-f16`` feature)."""

    def __init__(  # noqa: PLR0915 - one statement per buffer and pipeline of the lattice
        self,
        device: Any,  # Any: GPUDevice
        grid: Grid,
        storage: str = "f32",
    ) -> None:
        self.device = device
        self.grid = grid
        self.storage = storage
        cells = grid.cells
        # One set of populations, read and written in place (``stokes.fast.inplace``); a buffer's
        # size is a multiple of four bytes.
        size = (Q * cells * population_bytes(self.storage) + 3) // 4 * 4
        # **The populations must fit one binding** (``grid.cell_limit``). The runner sizes its grids
        # to that; a grid made without it once reached wgpu, which failed the bind group with
        # "exceeds max_*_buffer_binding_size" (148,960,000 bytes on a 128 MiB adapter, measured).
        binding = int(device.limits["max-storage-buffer-binding-size"])
        if size > binding:
            raise FastInvalid(
                f"{cells:,} cells need {size:,} bytes of populations, more than this GPU binds at "
                f"once ({binding:,} bytes); use a lower fidelity or 16-bit storage",
                details={"cells": cells, "bytes": size, "max_binding": binding},
            )
        import wgpu

        self._wgpu = wgpu
        kept = wgpu.BufferUsage.STORAGE
        self.f = device.create_buffer(size=size, usage=kept | wgpu.BufferUsage.COPY_DST)
        # The clock (``stokes.fast.wgsl.CLOCK``): a table of step numbers, one block a step of the
        # cycle, bound at a dynamic offset so each step of a batch reads its own.
        self._stride = max(16, int(device.limits["min-uniform-buffer-offset-alignment"]))
        table = np.zeros((CLOCK_STEPS, self._stride // 4), dtype=np.uint32)
        table[:, 0] = np.arange(CLOCK_STEPS, dtype=np.uint32)
        self.clock = device.create_buffer_with_data(data=table, usage=wgpu.BufferUsage.UNIFORM)
        self._clock = 0
        """Lattice steps taken (mod 2^32): its lowest bit is the next step's parity, and the
        whole of it seeds a 16-bit store's rounding."""
        self.flags = device.create_buffer(size=cells * 4, usage=kept | wgpu.BufferUsage.COPY_SRC)
        self.params = device.create_buffer(
            size=PARAM_WORDS * 4, usage=wgpu.BufferUsage.UNIFORM | wgpu.BufferUsage.COPY_DST
        )
        self.slice_params = device.create_buffer(
            size=PARAM_WORDS * 4, usage=wgpu.BufferUsage.UNIFORM | wgpu.BufferUsage.COPY_DST
        )
        # Each cell's velocity and density (the step writes them; the samples, the plane, the
        # temperature and the closures read them), its stress's running mean, and the
        # temperature in two buffers read and written in turn.
        self.vel = device.create_buffer(
            size=cells * 16, usage=kept | wgpu.BufferUsage.COPY_DST | wgpu.BufferUsage.COPY_SRC
        )
        self.mean = device.create_buffer(
            size=cells * 4, usage=kept | wgpu.BufferUsage.COPY_DST | wgpu.BufferUsage.COPY_SRC
        )
        self.t = [
            device.create_buffer(size=cells * 4, usage=kept | wgpu.BufferUsage.COPY_DST)
            for _ in range(2)
        ]
        self.tcurrent = 0
        self.thermal = False
        self._thermal: Any = None
        self._thermal_groups: list[Any] = []
        self.counters = device.create_buffer(
            size=8, usage=kept | wgpu.BufferUsage.COPY_SRC | wgpu.BufferUsage.COPY_DST
        )
        self.ports: Any = None
        self.masks: Any = None
        # The reacting preview's per-cell coupling and its table (``stokes.fast.reacting``): one
        # word of four a cell only while a reacting case is loaded, else a token buffer.
        self.rx: Any = None
        self.rtable = device.create_buffer(
            size=REACT_WORDS * 16, usage=wgpu.BufferUsage.UNIFORM | wgpu.BufferUsage.COPY_DST
        )
        self.reacting = False
        self.field_text = ""
        self.steps = 0
        """Lattice steps taken on this grid."""
        self._pipelines: dict[str, Any] = {}  # Any: wgpu pipelines built on first use, by shader
        self._step_group: Any = None
        self._step: Any = None
        self._classify: Any = None
        self._slice = device.create_compute_pipeline(
            layout="auto",
            compute={
                "module": device.create_shader_module(code=slice_shader()),
                "entry_point": "main",
            },
        )
        self._gather = device.create_compute_pipeline(
            layout="auto",
            compute={
                "module": device.create_shader_module(code=gather_shader()),
                "entry_point": "main",
            },
        )
        self._params_value = b""
        self.sa = False
        """Whether the Spalart-Allmaras eddy viscosity is solved (``stokes.fast.sa``): its buffers
        and pipelines exist only from the first time it is switched on."""
        self.chi: list[Any] = []
        self.dist: Any = None
        self._fields: list[tuple[str, bool]] = []
        self._sa: Any = None
        self._sa_groups: list[Any] = []
        self._dist: Any = None
        self._chi_current = 0

    # ------------------------------------------------------------------ set-up

    def update_ports(self, ports: NDArray[np.float32], masks: NDArray[np.uint32]) -> bool:
        """Rewrite the port tables in place when their sizes are unchanged (a speed or a pressure
        edited); False when they need ``load``."""
        if (
            self.ports is None
            or self.ports.size != ports.nbytes
            or self.masks is None
            or self.masks.size != masks.nbytes
        ):
            return False
        self.device.queue.write_buffer(self.ports, 0, np.ascontiguousarray(ports, np.float32))
        self.device.queue.write_buffer(self.masks, 0, np.ascontiguousarray(masks, np.uint32))
        return True

    def load(
        self,
        field_text: str,
        ports: NDArray[np.float32],
        masks: NDArray[np.uint32],
        zones: list[tuple[str, bool]] | None = None,
        thermal: bool = False,
        reacting: NDArray[np.float32] | None = None,
    ) -> None:
        """Compile the zones' fields into the classify and step shaders and upload the port
        tables. ``zones`` holds each zone's field text and whether it is a solid; without it
        ``field_text`` is the one fluid. ``thermal`` adds the temperature's step."""
        wgpu = self._wgpu
        device = self.device
        texts = zones if zones is not None else [(field_text, False)]
        field = [(compile_field(text), solid) for text, solid in texts]
        self.thermal = thermal
        storage = wgpu.BufferUsage.STORAGE | wgpu.BufferUsage.COPY_DST
        for old in (self.ports, self.masks):
            if old is not None:
                old.destroy()
        self.ports = device.create_buffer_with_data(
            data=np.ascontiguousarray(ports, np.float32), usage=storage
        )
        self.masks = device.create_buffer_with_data(
            data=np.ascontiguousarray(masks, np.uint32), usage=storage
        )
        self.field_text = field_text
        self._fields = field
        self.reacting = reacting is not None
        if self.rx is not None:
            self.rx.destroy()
        self.rx = device.create_buffer(
            size=(self.grid.cells if self.reacting else 1) * 16,
            usage=storage | wgpu.BufferUsage.COPY_SRC,
        )
        if reacting is not None:
            self.set_table(reacting)
        nx, ny, flat = self.grid.nx, self.grid.ny, self.grid.flat
        self._classify = device.create_compute_pipeline(
            layout="auto",
            compute={
                "module": device.create_shader_module(
                    code=classify_shader(field, nx, ny, self.storage, flat)
                ),
                "entry_point": "main",
            },
        )
        # The step's layout is written out, not derived: its clock is bound at a dynamic offset.
        kinds = wgpu.BufferBindingType
        bindings = [
            kinds.storage,  # the populations
            kinds.read_only_storage,  # the flags
            kinds.uniform,  # the params
            kinds.read_only_storage,  # the ports
            kinds.read_only_storage,  # the masks
            kinds.storage,  # the counters
            kinds.storage,  # the velocities
            kinds.storage,  # the stress's mean
        ]
        layout = device.create_bind_group_layout(
            entries=[
                *(
                    {
                        "binding": index,
                        "visibility": wgpu.ShaderStage.COMPUTE,
                        "buffer": {"type": kind},
                    }
                    for index, kind in enumerate(bindings)
                ),
                {
                    "binding": 8,
                    "visibility": wgpu.ShaderStage.COMPUTE,
                    "buffer": {"type": kinds.uniform, "has_dynamic_offset": True},
                },
                {
                    "binding": 9,
                    "visibility": wgpu.ShaderStage.COMPUTE,
                    "buffer": {"type": kinds.storage},
                },
            ]
        )
        self._step = device.create_compute_pipeline(
            layout=device.create_pipeline_layout(bind_group_layouts=[layout]),
            compute={
                "module": device.create_shader_module(
                    code=step_shader(field, nx, ny, self.storage, flat)
                ),
                "entry_point": "main",
            },
        )
        self._step_group = device.create_bind_group(
            layout=layout,
            entries=[
                _entry(0, self.f),
                _entry(1, self.flags),
                _entry(2, self.params),
                _entry(3, self.ports),
                _entry(4, self.masks),
                _entry(5, self.counters),
                _entry(6, self.vel),
                _entry(7, self.mean),
                {"binding": 8, "resource": {"buffer": self.clock, "offset": 0, "size": 16}},
                _entry(9, self.rx),
            ],
        )
        self._thermal = device.create_compute_pipeline(
            layout="auto",
            compute={
                "module": device.create_shader_module(code=thermal_shader(nx, ny, flat)),
                "entry_point": "main",
            },
        )
        layout = self._thermal.get_bind_group_layout(0)
        self._thermal_groups = [
            device.create_bind_group(
                layout=layout,
                entries=[
                    _entry(0, self.t[a]),
                    _entry(1, self.t[1 - a]),
                    _entry(2, self.flags),
                    _entry(3, self.params),
                    _entry(4, self.ports),
                    _entry(5, self.masks),
                    _entry(6, self.vel),
                    _entry(7, self.mean),
                    _entry(8, self.rx),
                    _entry(9, self.rtable),
                ],
            )
            for a in (0, 1)
        ]
        if self.sa:
            self._build_sa()

    def set_table(self, table: NDArray[np.float32]) -> None:
        """The reacting preview's flamelet table (``Flamelet.gpu_table``)."""
        data = np.ascontiguousarray(table, dtype=np.float32)
        if data.shape != (REACT_WORDS, 4):
            raise ValueError(f"the flamelet table is {data.shape}, not {(REACT_WORDS, 4)}")
        self.device.queue.write_buffer(self.rtable, 0, data)

    def read_react(self) -> NDArray[np.float32]:
        """Every cell's reacting coupling ``(source, nu ratio, eddy nu, 0)``: for the tests."""
        return (
            np.frombuffer(read_buffer(self.device, self.rx), dtype=np.float32).reshape(-1, 4).copy()
        )

    def set_sa(self, on: bool) -> None:
        """Switch the Spalart-Allmaras eddy viscosity on or off (``stokes.fast.sa``). Switching it
        on makes its buffers and pipelines the first time, starts the variable at the inlet's
        value everywhere and clears the eddy viscosity (the buffer is the shear-improved
        closure's stress mean otherwise); the wall distance is computed for the current cells.
        Call it after ``load``."""
        if on == self.sa:
            return
        self.sa = on
        if not on:
            if self.chi:
                encoder = self.device.create_command_encoder()
                encoder.clear_buffer(self.mean)
                self.device.queue.submit([encoder.finish()])
            return
        self._build_sa()
        encoder = self.device.create_command_encoder()
        for buffer in (*self.chi, self.mean):
            encoder.clear_buffer(buffer)
        self.device.queue.submit([encoder.finish()])
        self._chi_current = 0
        self._compute_distance()

    def _build_sa(self) -> None:
        """The model's buffers (once) and its pipelines for the loaded field."""
        wgpu = self._wgpu
        device = self.device
        cells = self.grid.cells
        kept = wgpu.BufferUsage.STORAGE
        if not self.chi:
            self.chi = [
                device.create_buffer(
                    size=cells * 4,
                    usage=kept | wgpu.BufferUsage.COPY_DST | wgpu.BufferUsage.COPY_SRC,
                )
                for _ in range(2)
            ]
            self.dist = device.create_buffer(size=cells * 4, usage=kept | wgpu.BufferUsage.COPY_SRC)
        nx, ny = self.grid.nx, self.grid.ny
        self._sa = device.create_compute_pipeline(
            layout="auto",
            compute={
                "module": device.create_shader_module(code=sa_shader(nx, ny)),
                "entry_point": "main",
            },
        )
        layout = self._sa.get_bind_group_layout(0)
        self._sa_groups = [
            device.create_bind_group(
                layout=layout,
                entries=[
                    _entry(0, self.chi[a]),
                    _entry(1, self.chi[1 - a]),
                    _entry(2, self.flags),
                    _entry(3, self.params),
                    _entry(4, self.ports),
                    _entry(5, self.vel),
                    _entry(6, self.dist),
                    _entry(7, self.mean),
                ],
            )
            for a in (0, 1)
        ]
        self._dist = device.create_compute_pipeline(
            layout="auto",
            compute={
                "module": device.create_shader_module(code=distance_shader(self._fields)),
                "entry_point": "main",
            },
        )

    def _compute_distance(self) -> None:
        """The wall distance of every fluid cell, in cells, from the loaded field."""
        if self._dist is None or self.dist is None:
            return
        group = self.device.create_bind_group(
            layout=self._dist.get_bind_group_layout(0),
            entries=[
                _entry(0, self.flags),
                _entry(1, self.params),
                _entry(2, self.dist),
                _entry(3, self.masks),
            ],
        )
        self._run(self._dist, group, self._groups(self.grid.cells))

    def read_distance(self) -> NDArray[np.float32]:
        """Every cell's wall distance in cells (1 where it is no fluid): for the tests."""
        assert self.dist is not None
        return np.frombuffer(read_buffer(self.device, self.dist), dtype=np.float32).copy()

    def read_eddy_viscosity(self) -> NDArray[np.float32]:
        """Every cell's eddy viscosity in lattice units (the model's): for the tests."""
        return np.frombuffer(read_buffer(self.device, self.mean), dtype=np.float32).copy()

    def read_chi(self) -> NDArray[np.float32]:
        """Every cell's ``chi`` (``nu~`` over the molecular viscosity), for the tests."""
        raw = np.frombuffer(read_buffer(self.device, self.chi[self._chi_current]), dtype=np.float32)
        return raw + np.float32(SA_CHI_IN)

    def set_params(self, value: bytes) -> None:
        if value != self._params_value:
            self.device.queue.write_buffer(self.params, 0, value)
            self._params_value = value

    def classify(self, init_params: bytes) -> None:
        """Re-classify every cell from the field; with ``init`` in the params, start at rest."""
        self.device.queue.write_buffer(self.params, 0, init_params)
        group = self.device.create_bind_group(
            layout=self._classify.get_bind_group_layout(0),
            entries=[
                _entry(0, self.f),
                _entry(1, self.flags),
                _entry(2, self.params),
                _entry(3, self.ports),
                _entry(4, self.masks),
                _entry(5, self.t[self.tcurrent]),
                _entry(6, self.vel),
                _entry(7, self.mean),
            ],
        )
        self._run(self._classify, group, self._groups(self.grid.cells))
        if self.sa:
            self._compute_distance()
        # Back to the stepping params; until they are set, the classify params stay (nothing steps).
        if self._params_value:
            self.device.queue.write_buffer(self.params, 0, self._params_value)

    def reset(self) -> None:
        """Every population back to rest: the buffers are cleared on the GPU. (They were filled
        from a host array of nineteen floats a cell: 2 GB of host memory and as much again to
        upload at 28 million cells, on every start, fidelity change and recovery.)"""
        encoder = self.device.create_command_encoder()
        for buffer in (self.f, self.vel, self.mean, *self.chi, *([self.rx] if self.rx else [])):
            encoder.clear_buffer(buffer)
        self.device.queue.submit([encoder.finish()])

    def reset_flow(self) -> None:
        """The flow back to rest, the scalar and a reacting case's coupling (``rx``: the density,
        the viscosity) kept: a flame's flow starts again around the flame it has (ADR-0047
        decision 39)."""
        encoder = self.device.create_command_encoder()
        for buffer in (self.f, self.vel, self.mean, *self.chi):
            encoder.clear_buffer(buffer)
        self.device.queue.submit([encoder.finish()])

    # ------------------------------------------------------------------ stepping and sampling

    def step(self, count: int, thermal_steps: int = 1) -> None:
        """``count`` lattice steps; with the temperature solved, each is followed by
        ``thermal_steps`` of its own (more than one lets a steady flow's temperature catch up)."""
        gx, gy = self._groups(self.grid.cells)
        remaining = count
        while remaining > 0:
            # One pass takes no more steps than the clock has blocks; it starts at block 0 or
            # 1, whichever has the parity of the steps taken, and the params' last word (after
            # ``set_params``, which writes 0) is the step count at block 0.
            first = self._clock & 1
            steps = min(remaining, CLOCK_STEPS - first)
            if self._params_value:
                base = (self._clock - first) & 0xFFFFFFFF
                self.device.queue.write_buffer(self.params, 92, struct.pack("<I", base))
            encoder = self.device.create_command_encoder()
            compute = encoder.begin_compute_pass()
            alternate = self.thermal or self.sa
            if not alternate:
                compute.set_pipeline(self._step)
            for block in range(first, first + steps):
                if alternate:
                    compute.set_pipeline(self._step)
                # The step's own block of the clock: its parity and, with the base, its draws.
                compute.set_bind_group(0, self._step_group, [block * self._stride])
                compute.dispatch_workgroups(gx, gy, 1)
                if self.sa:
                    # The eddy viscosity's step, with the velocities the flow's step just wrote;
                    # the temperature's step then reads its result.
                    compute.set_pipeline(self._sa)
                    compute.set_bind_group(0, self._sa_groups[self._chi_current])
                    compute.dispatch_workgroups(gx, gy, 1)
                    self._chi_current = 1 - self._chi_current
                if self.thermal:
                    # The temperature's step, with the velocities the flow's step just wrote.
                    compute.set_pipeline(self._thermal)
                    for _ in range(thermal_steps):
                        compute.set_bind_group(0, self._thermal_groups[self.tcurrent])
                        compute.dispatch_workgroups(gx, gy, 1)
                        self.tcurrent = 1 - self.tcurrent
            compute.end()
            self.device.queue.submit([encoder.finish()])
            self._clock = (self._clock + steps) & 0xFFFFFFFF
            remaining -= steps
        self.steps += count

    def prolong(self, other: Lattice, velocity: float, density: float, start: bytes) -> None:
        """Start this lattice from ``other``'s solution of the same case (the warm start, ADR-0047
        addendum 4): its velocity, density and temperature interpolated to this lattice's cells,
        then the populations built from them. ``velocity`` and ``density`` are what the other
        lattice's velocity and density deviation are worth in this one's units; ``start`` is this
        lattice's params with ``start`` set. Call it after ``classify``."""
        wgpu = self._wgpu
        pipeline = self._pipeline("prolong", prolong_shader)
        grid = other.grid
        block = self.device.create_buffer_with_data(
            data=struct.pack(
                "<4I8f",
                grid.nx,
                grid.ny,
                grid.nz,
                0,
                grid.origin[0] * 1e3,
                grid.origin[1] * 1e3,
                grid.origin[2] * 1e3,
                grid.dx * 1e3,
                velocity,
                density,
                0.0,
                0.0,
            ),
            usage=wgpu.BufferUsage.UNIFORM,
        )
        group = self.device.create_bind_group(
            layout=pipeline.get_bind_group_layout(0),
            entries=[
                _entry(0, other.vel),
                _entry(1, other.flags),
                _entry(2, other.t[other.tcurrent]),
                _entry(3, self.flags),
                _entry(4, self.vel),
                _entry(5, self.t[self.tcurrent]),
                _entry(6, self.params),
                _entry(7, block),
            ],
        )
        self._run(pipeline, group, self._groups(self.grid.cells))
        # The populations are built as what an even step leaves, and the clock moves on.
        self.device.queue.write_buffer(self.params, 0, start)
        self._run(self._step, self._step_group, self._groups(self.grid.cells), [0])
        self._clock = 1
        if self._params_value:
            self.device.queue.write_buffer(self.params, 0, self._params_value)
        self.finish()
        block.destroy()

    def rescale(self, velocity: float, density: float, start: bytes) -> None:
        """Keep the flow when the lattice speed changes on these cells: every velocity times
        ``velocity`` and every density deviation times ``density`` (what they are worth in the new
        units), then the populations built from them as ``prolong`` builds them. The closure's
        stress mean is cleared (it was in the old units; it builds again in a few steps).
        ``start`` is the lattice's new params with ``start`` set."""
        wgpu = self._wgpu
        pipeline = self._pipeline("rescale", rescale_shader)
        block = self.device.create_buffer_with_data(
            data=struct.pack("<4f", velocity, density, 0.0, 0.0), usage=wgpu.BufferUsage.UNIFORM
        )
        group = self.device.create_bind_group(
            layout=pipeline.get_bind_group_layout(0),
            entries=[
                _entry(0, self.flags),
                _entry(1, self.vel),
                _entry(2, self.params),
                _entry(3, block),
            ],
        )
        self._run(pipeline, group, self._groups(self.grid.cells))
        encoder = self.device.create_command_encoder()
        encoder.clear_buffer(self.mean)
        self.device.queue.submit([encoder.finish()])
        self.device.queue.write_buffer(self.params, 0, start)
        self._run(self._step, self._step_group, self._groups(self.grid.cells), [0])
        self._clock = 1
        if self._params_value:
            self.device.queue.write_buffer(self.params, 0, self._params_value)
        self.finish()
        block.destroy()

    def finish(self) -> None:
        """Wait for the queued steps: a tiny read waits for every submission before it."""
        read_buffer(self.device, self.counters, 0, 8)

    def take_counters(self) -> tuple[int, int]:
        """(cells the guard acted on, cells that went NaN) since the last call; then zero them."""
        raw = np.frombuffer(read_buffer(self.device, self.counters, 0, 8), dtype=np.uint32)
        self.device.queue.write_buffer(self.counters, 0, np.zeros(2, dtype=np.uint32))
        return int(raw[0]), int(raw[1])

    def read_flags(self) -> NDArray[np.uint32]:
        return np.frombuffer(read_buffer(self.device, self.flags), dtype=np.uint32).copy()

    def sample_plane(self, axis: int, plane: int, params: bytes) -> NDArray[np.float32]:
        """``(2, n2, n1, 4)``: the plane's velocity and density deviation (1e30 for a cell that
        is not a fluid), then each cell's temperature (less the reference) and code."""
        wgpu = self._wgpu
        n1, n2 = _plane_dims(self.grid, axis)
        out = self.device.create_buffer(
            size=2 * n1 * n2 * 16, usage=wgpu.BufferUsage.STORAGE | wgpu.BufferUsage.COPY_SRC
        )
        self.device.queue.write_buffer(self.slice_params, 0, params)
        group = self.device.create_bind_group(
            layout=self._slice.get_bind_group_layout(0),
            entries=[
                _entry(0, self.vel),
                _entry(1, self.flags),
                _entry(2, self.slice_params),
                _entry(3, out),
                _entry(4, self.t[self.tcurrent]),
            ],
        )
        self._run(self._slice, group, ((n1 + 7) // 8, (n2 + 7) // 8))
        data = (
            np.frombuffer(read_buffer(self.device, out), dtype=np.float32)
            .reshape(2, n2, n1, 4)
            .copy()
        )
        out.destroy()
        return data

    def gather(self, cells: NDArray[np.uint32]) -> NDArray[np.float32]:
        """``(m, 4)``: velocity and the density's deviation from 1 at the listed cells."""
        return self.gather_all(cells)[0]

    def gather_all(
        self, cells: NDArray[np.uint32]
    ) -> tuple[NDArray[np.float32], NDArray[np.float32]]:
        """``(m, 4)`` as ``gather``, and ``(m,)``: the cells' temperatures less the reference."""
        wgpu = self._wgpu
        if cells.size == 0:
            return np.zeros((0, 4), dtype=np.float32), np.zeros(0, dtype=np.float32)
        ids = self.device.create_buffer_with_data(
            data=np.ascontiguousarray(cells, np.uint32), usage=wgpu.BufferUsage.STORAGE
        )
        out = self.device.create_buffer(
            size=2 * cells.size * 16, usage=wgpu.BufferUsage.STORAGE | wgpu.BufferUsage.COPY_SRC
        )
        group = self.device.create_bind_group(
            layout=self._gather.get_bind_group_layout(0),
            entries=[
                _entry(0, self.vel),
                _entry(1, ids),
                _entry(2, out),
                _entry(3, self.t[self.tcurrent]),
            ],
        )
        self._run(self._gather, group, ((cells.size + GROUP - 1) // GROUP, 1))
        data = (
            np.frombuffer(read_buffer(self.device, out), dtype=np.float32).reshape(2, -1, 4).copy()
        )
        ids.destroy()
        out.destroy()
        return data[0], data[1, :, 0].copy()

    def destroy(self) -> None:
        for buffer in (
            self.f,
            self.flags,
            self.params,
            self.clock,
            self.slice_params,
            self.counters,
            self.vel,
            self.mean,
            *self.t,
            *self.chi,
            self.dist,
            self.ports,
            self.masks,
            self.rx,
            self.rtable,
        ):
            if buffer is not None:
                buffer.destroy()

    # ------------------------------------------------------------------ helpers

    def _pipeline(self, name: str, shader: Callable[[], str]) -> Any:  # Any: a wgpu pipeline
        """A compute pipeline built from ``shader`` the first time it is asked for."""
        if name not in self._pipelines:
            self._pipelines[name] = self.device.create_compute_pipeline(
                layout="auto",
                compute={
                    "module": self.device.create_shader_module(code=shader()),
                    "entry_point": "main",
                },
            )
        return self._pipelines[name]

    def _groups(self, count: int) -> tuple[int, int]:
        groups = (count + GROUP - 1) // GROUP
        return min(groups, MAX_GROUPS), (groups + MAX_GROUPS - 1) // MAX_GROUPS

    def _run(
        self,
        pipeline: Any,  # Any: wgpu objects
        group: Any,
        size: tuple[int, int],
        offsets: list[int] | None = None,
    ) -> None:
        encoder = self.device.create_command_encoder()
        compute = encoder.begin_compute_pass()
        compute.set_pipeline(pipeline)
        compute.set_bind_group(0, group, offsets or [])
        compute.dispatch_workgroups(size[0], size[1], 1)
        compute.end()
        self.device.queue.submit([encoder.finish()])


def _entry(binding: int, buffer: Any) -> dict[str, Any]:  # Any: a wgpu buffer; JSON-like entry
    return {"binding": binding, "resource": {"buffer": buffer, "offset": 0, "size": buffer.size}}


def _plane_dims(grid: Grid, axis: int) -> tuple[int, int]:
    """The plane's (first, second) in-plane cell counts, in the slice shader's order."""
    if axis == 0:
        return grid.ny, grid.nz
    if axis == 1:
        return grid.nx, grid.nz
    return grid.nx, grid.ny
