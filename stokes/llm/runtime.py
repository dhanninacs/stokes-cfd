"""Run a local model: `llama-server` on 127.0.0.1, tuned for tokens per second (ADR-0056).

**The flags, and why**: every layer on the GPU (`-ngl 999`); flash attention (`-fa on`); the KV
cache in f16 when the GPU has room and `q8_0` when it is tight (q8 halves the memory but reads
prompts 22 % slower here); `--jinja` so the model's own chat template formats tools; thinking off by
default (`enable_thinking: false`: a tool call needs no essay first, and Qwen 3.x can otherwise
put the call in its reasoning channel); one slot (`-np 1`), so the whole context is one
conversation's. A mixture-of-experts model that does not fit keeps some layers' experts on the
CPU (`--n-cpu-moe`), which is much faster than splitting whole layers. The server takes a random
API key per start, so nothing else on the computer can use it.

The process is confined to a kill-on-close Job Object on Windows (it dies with Stokes).
Import rule: stdlib only.
"""

from __future__ import annotations

import json
import math
import os
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from stokes.llm.catalogue import LocalModel
from stokes.llm.store import AssistantError
from stokes.log import fields, get_logger

log = get_logger(__name__)

START_TIMEOUT = 180.0


class RuntimeMissing(AssistantError):
    code = "assistant.runtime_missing"


class StartFailed(AssistantError):
    code = "assistant.start_failed"


def gpu_memory() -> float | None:
    """Free-able memory of the first NVIDIA GPU in GiB (total), or None without one."""
    program = shutil.which("nvidia-smi")
    if program is None:
        return None
    try:
        out = subprocess.run(  # noqa: S603 - argv list, the driver's own tool
            [program, "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    first = out.strip().splitlines()[0] if out.strip() else ""
    try:
        return float(first) / 1024.0
    except ValueError:
        return None


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def server_args(
    program: Path,
    entry: LocalModel,
    model_file: Path,
    *,
    port: int,
    key: str,
    vram: float | None,
    context: int | None = None,
    think: bool = False,
) -> list[str]:
    """The argv for one model; pure, so it is tested without a GPU."""
    ctx = int(context or entry.context)
    args = [
        str(program),
        "-m",
        str(model_file),
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--api-key",
        key,
        "-c",
        str(ctx),
        "-np",
        "1",
        "--jinja",
        "-fa",
        "on",
        "--chat-template-kwargs",
        json.dumps({"enable_thinking": bool(think)}, separators=(",", ":")),
    ]
    if vram is None:
        args += ["-ngl", "0", "-t", str(max(1, (os.cpu_count() or 2) // 2))]
        return args
    args += ["-ngl", "999"]
    # Measured on an RTX 4000 Ada (Qwen 3.5 4B, 2026-12-13): an 8-bit KV cache generates as fast
    # as f16 (86 tok/s) but reads prompts 22 % slower (5,032 vs 6,439 tok/s), and an agent re-reads
    # long prompts every turn - so f16 when the GPU has room, 8-bit only when memory is tight.
    if vram < entry.vram + 2.0:
        args += ["--cache-type-k", "q8_0", "--cache-type-v", "q8_0"]
    if entry.moe_layers and entry.vram > vram:
        # Experts are most of a MoE's weights: move the fewest layers' worth that make it fit.
        per_layer = entry.vram / entry.moe_layers
        args += [
            "--n-cpu-moe",
            str(min(entry.moe_layers, math.ceil((entry.vram - vram + 1.0) / per_layer))),
        ]
    return args


@dataclass
class Endpoint:
    """Where the assistant sends chat requests: a local server we started, or the user's own."""

    base_url: str
    model: str
    key: str = ""
    label: str = ""
    process: subprocess.Popen[bytes] | None = field(default=None, repr=False)
    log_path: Path | None = None

    def to_json(self) -> dict[str, Any]:  # Any: JSON
        return {
            "base_url": self.base_url,
            "model": self.model,
            "label": self.label,
            "local": self.process is not None,
            "pid": self.process.pid if self.process is not None else None,
        }


def _healthy(base_url: str, key: str) -> bool:
    request = urllib.request.Request(  # noqa: S310 - our own server on 127.0.0.1
        base_url.removesuffix("/v1") + "/health", headers={"Authorization": f"Bearer {key}"}
    )
    try:
        with urllib.request.urlopen(request, timeout=2) as response:  # noqa: S310 - 127.0.0.1
            return bool(response.status == 200)
    except OSError:
        return False


def start(
    program: Path,
    entry: LocalModel,
    model_file: Path,
    *,
    log_dir: Path,
    vram: float | None,
    think: bool = False,
    cancel: threading.Event | None = None,
) -> Endpoint:
    """Start `llama-server` and wait until it answers; raise with the log's tail if it does not."""
    port, key = free_port(), secrets.token_urlsafe(24)
    argv = server_args(program, entry, model_file, port=port, key=key, vram=vram, think=think)
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "llama-server.log"
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    with log_path.open("wb") as sink:
        process = subprocess.Popen(  # noqa: S603 - argv list, our own downloaded program
            argv,
            cwd=str(program.parent),
            stdout=sink,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            creationflags=flags,
        )
    if sys.platform == "win32":
        from stokes.implicit.runner import _confine  # the shared kill-on-close Job Object

        _confine(process.pid)
    base = f"http://127.0.0.1:{port}/v1"
    deadline = time.monotonic() + START_TIMEOUT
    while time.monotonic() < deadline:
        if process.poll() is not None or (cancel is not None and cancel.is_set()):
            break
        if _healthy(base, key):
            log.info("local model up", extra=fields(model=entry.id, port=port))
            return Endpoint(base, entry.id, key, entry.label, process, log_path)
        time.sleep(0.5)
    stop(Endpoint(base, entry.id, key, entry.label, process, log_path))
    tail = log_path.read_text(encoding="utf-8", errors="replace")[-1500:]
    raise StartFailed(
        f"{entry.label} did not start: " + (tail.strip().splitlines() or ["no output"])[-1],
        details={"log_tail": tail},
    )


def stop(endpoint: Endpoint | None) -> None:
    if endpoint is None or endpoint.process is None:
        return
    process = endpoint.process
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
