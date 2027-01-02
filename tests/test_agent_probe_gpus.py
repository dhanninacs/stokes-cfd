"""The probe's GPU list (ADR-0060): `nvidia-smi` CSV is untrusted input, read line by line."""

from __future__ import annotations

import pytest

from stokes_agent import probe
from stokes_agent.probe import MAX_GPUS, WSL_NVIDIA_SMI, nvidia_smi, parse_gpus


def test_a_card_is_read_with_its_memory_and_compute_capability() -> None:
    gpus = parse_gpus("NVIDIA RTX 4000 Ada Generation, 20475, 8.9, 597.21\n")
    assert gpus == [
        {
            "name": "NVIDIA RTX 4000 Ada Generation",
            "memory_bytes": 20475 * 1024 * 1024,
            "compute_capability": "8.9",
            "driver": "597.21",
        }
    ]


def test_odd_lines_are_skipped_and_the_rest_kept() -> None:
    text = "garbage\nA100, [N/A], 8.0, 1\nNVIDIA A100-SXM4-80GB, 81920, 8.0, 550.1\n"
    assert [gpu["name"] for gpu in parse_gpus(text)] == ["NVIDIA A100-SXM4-80GB"]


def test_the_list_is_bounded() -> None:
    assert len(parse_gpus("G, 1024, 8.0, 1\n" * 100)) == MAX_GPUS


def test_wsls_own_nvidia_smi_is_found_off_the_path(monkeypatch: pytest.MonkeyPatch) -> None:
    """ADR-0062, the SSH run: an agent started over SSH in WSL has no `/usr/lib/wsl/lib` on `PATH`,
    and the probe reported no card at all."""
    monkeypatch.setattr(probe.shutil, "which", lambda name: None)
    monkeypatch.setattr(probe.platform, "system", lambda: "Linux")
    monkeypatch.setattr(probe.os, "access", lambda path, mode: path == WSL_NVIDIA_SMI)
    assert nvidia_smi() == WSL_NVIDIA_SMI


def test_the_path_wins_and_other_systems_do_not_look_for_wsl(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(probe.os, "access", lambda path, mode: True)
    monkeypatch.setattr(probe.platform, "system", lambda: "Linux")
    monkeypatch.setattr(probe.shutil, "which", lambda name: "/usr/bin/nvidia-smi")
    assert nvidia_smi() == "/usr/bin/nvidia-smi"
    monkeypatch.setattr(probe.shutil, "which", lambda name: None)
    monkeypatch.setattr(probe.platform, "system", lambda: "Windows")
    assert nvidia_smi() is None
