"""Choosing Fast mode's hardware (ADR-0047 addendum 9): the GPU by default, the CPU through the
system's software adapter, or one adapter by id. The rules are checked against stand-in adapters;
the last test runs a real preview on the CPU where the computer has a software adapter."""

from __future__ import annotations

from typing import Any

import pytest

import stokes.api.commands.fast as fast_commands
import stokes.fast.device as device_module
from stokes.api.session import Session
from stokes.errors import StokesError
from stokes.fast.device import CPU, GPU, list_adapters, open_device
from stokes.fast.errors import FastInvalid, FastUnavailable


class _Device:
    def __init__(self, name: str) -> None:
        self.name = name

    def destroy(self) -> None:
        pass


class _Adapter:
    """What ``open_device`` reads of a wgpu adapter."""

    def __init__(self, name: str, backend: str, kind: str, compute: int = 1024) -> None:
        self.info = {"device": name, "backend_type": backend, "adapter_type": kind}
        self.limits = {
            "max-storage-buffer-binding-size": 1 << 30,
            "max-buffer-size": 1 << 30,
            "max-storage-buffers-per-shader-stage": 8,
            "max-compute-invocations-per-workgroup": compute,
        }
        self.features: set[str] = set()
        self.opened = False

    def request_device_sync(self, **_: Any) -> _Device:  # Any: wgpu's keyword arguments
        self.opened = True
        return _Device(self.info["device"])


class _Gpu:
    def __init__(self, adapters: list[_Adapter], preferred: _Adapter | None) -> None:
        self._adapters = adapters
        self._preferred = preferred

    def enumerate_adapters_sync(self) -> list[_Adapter]:
        return list(self._adapters)

    def request_adapter_sync(self, **_: Any) -> _Adapter | None:  # Any: wgpu's keywords
        return self._preferred


class _Wgpu:
    def __init__(self, adapters: list[_Adapter], preferred: _Adapter | None) -> None:
        self.gpu = _Gpu(adapters, preferred)


NVIDIA_VK = _Adapter("NVIDIA RTX", "Vulkan", "DiscreteGPU")
NVIDIA_DX = _Adapter("NVIDIA RTX", "D3D12", "DiscreteGPU")
NVIDIA_GL = _Adapter("NVIDIA RTX/PCIe/SSE2", "OpenGL", "Unknown")
INTEL_VK = _Adapter("Intel UHD", "Vulkan", "IntegratedGPU")
WARP = _Adapter("Microsoft Basic Render Driver", "D3D12", "CPU")
NO_COMPUTE = _Adapter("Old GL", "OpenGL", "Unknown", compute=0)


def _install(
    monkeypatch: pytest.MonkeyPatch, adapters: list[_Adapter], preferred: _Adapter | None
) -> None:
    fake = _Wgpu(adapters, preferred)
    monkeypatch.setattr(device_module, "_wgpu", lambda: fake)


def test_one_entry_per_device_gpus_first_and_the_cpu_last(monkeypatch: pytest.MonkeyPatch) -> None:
    """A GPU reached through Vulkan, Direct3D 12 and OpenGL is listed once, by its best backend;
    an adapter without compute shaders is not listed; the CPU's software adapter comes last."""
    _install(monkeypatch, [WARP, NVIDIA_DX, NVIDIA_GL, NVIDIA_VK, NO_COMPUTE, INTEL_VK], NVIDIA_VK)
    listed = list_adapters()
    assert [a.id for a in listed] == [
        "Vulkan:NVIDIA RTX",
        "Vulkan:Intel UHD",
        "D3D12:Microsoft Basic Render Driver",
    ]
    assert [a.software for a in listed] == [False, False, True]


def test_the_gpu_is_the_default_and_never_a_software_adapter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install(monkeypatch, [NVIDIA_VK, WARP], NVIDIA_VK)
    opened, info = open_device()
    assert opened.name == "NVIDIA RTX" and info.id == "Vulkan:NVIDIA RTX" and not info.software

    # A computer whose best adapter is the software one has no GPU: the refusal names the CPU.
    _install(monkeypatch, [WARP], WARP)
    with pytest.raises(FastUnavailable) as caught:
        open_device(GPU)
    assert caught.value.details["reason"] == "no_gpu" and "CPU" in caught.value.message


def test_the_cpu_is_the_software_adapter(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch, [NVIDIA_VK, WARP], NVIDIA_VK)
    opened, info = open_device(CPU)
    assert opened.name == "Microsoft Basic Render Driver" and info.software

    _install(monkeypatch, [NVIDIA_VK], NVIDIA_VK)
    with pytest.raises(FastUnavailable) as caught:
        open_device(CPU)
    assert caught.value.details["reason"] == "no_cpu_adapter"
    assert "mesa-vulkan-drivers" in caught.value.message


def test_one_adapter_by_its_id_and_an_unknown_id_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install(monkeypatch, [NVIDIA_VK, INTEL_VK, WARP], NVIDIA_VK)
    _, info = open_device("Vulkan:Intel UHD")
    assert info.name == "Intel UHD"
    with pytest.raises(FastInvalid) as caught:
        open_device("Vulkan:Nothing")
    assert caught.value.details == {"device": "Vulkan:Nothing"}
    assert "Vulkan:Intel UHD" in caught.value.message


def test_the_check_offers_the_cpu_where_there_is_no_gpu(monkeypatch: pytest.MonkeyPatch) -> None:
    """``fast.check`` says Fast mode runs on a computer with only the CPU's adapter, with ``cpu``
    to offer first and why there is no GPU; with a GPU, ``gpu`` is offered first."""
    monkeypatch.setattr(fast_commands, "_available", None)
    _install(monkeypatch, [WARP], WARP)
    checked = Session().execute("fast.check")
    assert checked["available"] is True and checked["default"] == "cpu"
    assert checked["gpu_error"]["details"]["reason"] == "no_gpu"
    assert [d["software"] for d in checked["devices"]] == [True]

    monkeypatch.setattr(fast_commands, "_available", None)
    _install(monkeypatch, [NVIDIA_VK, WARP], NVIDIA_VK)
    checked = Session().execute("fast.check")
    assert checked["default"] == "gpu" and checked["adapter"]["id"] == "Vulkan:NVIDIA RTX"
    assert len(checked["devices"]) == 2

    monkeypatch.setattr(fast_commands, "_available", None)
    _install(monkeypatch, [], None)
    checked = Session().execute("fast.check")
    assert checked["available"] is False and checked["error"]["details"]["reason"] == "no_gpu"
    monkeypatch.setattr(fast_commands, "_available", None)


def test_an_unknown_device_is_refused_before_the_running_preview_stops(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from stokes.api.fast_state import fast_of

    _install(monkeypatch, [NVIDIA_VK, WARP], NVIDIA_VK)
    session = Session()
    session.execute("project.new", name="empty")
    stopped: list[bool] = []
    service = fast_of(session)

    def no_stop() -> bool:
        stopped.append(True)
        return True

    monkeypatch.setattr(service, "stop", no_stop)
    with pytest.raises(StokesError) as caught:
        session.execute("fast.start", device="Vulkan:Nothing")
    assert caught.value.code == "fast.invalid" and caught.value.details == {
        "device": "Vulkan:Nothing"
    }
    assert stopped == []
