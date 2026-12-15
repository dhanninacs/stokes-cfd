"""The local models and the runtime the assistant can download (ADR-0056).

**Why a short, pinned list**: a user picks a model from a drop-down, not from a hub search. Each
entry names one GGUF file at one commit-independent SHA-256, so a download is checked byte for byte
and the same choice gives the same model on every computer. The models were chosen for tool calls
(the assistant does nothing else): Qwen 3.5 and 3.6, Apache-2.0, on their published BFCL-v4 scores
(9B 66.1, 4B 50.3; Qwen's own figures as reported by third parties). **Then measured on
Stokes** (`stokes.llm.bench`, 2026-12-14, two runs of 13 tasks each on an RTX 4000 Ada): with the
guard rails of `stokes.llm.guard` every model passed every task with no false claims; the 35B-A3B
made no failed call, the 9B three, the 4B three to seven. `best_fit` suggests from that.
The runtime is llama.cpp's `llama-server` (MIT), a separate
program driven over HTTP on 127.0.0.1, never linked.

Sizes are bytes; `vram` is what the weights plus a 32k quantised KV cache need, in GiB, measured
from the file size plus a margin (not a benchmark). Import rule: stdlib only.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class LocalModel:
    """One downloadable model file."""

    id: str
    label: str
    summary: str
    repo: str
    file: str
    size: int
    sha256: str
    licence: str
    params: str
    vram: float
    context: int = 32768
    #: Mixture-of-experts layers: when the weights do not fit, this many layers' experts can run
    #: on the CPU (`--n-cpu-moe`) and the rest stay on the GPU.
    moe_layers: int = 0
    recommended: bool = False
    tags: tuple[str, ...] = ()

    @property
    def url(self) -> str:
        return f"https://huggingface.co/{self.repo}/resolve/main/{self.file}"

    def to_json(self) -> dict[str, Any]:  # Any: JSON
        out = asdict(self)
        out["url"] = self.url
        out["tags"] = list(self.tags)
        return out


@dataclass(frozen=True)
class RuntimeBuild:
    """One llama.cpp release archive (the server and its CUDA runtime are two zips)."""

    id: str
    label: str
    platform: str
    tag: str
    archives: tuple[tuple[str, int, str], ...] = field(default_factory=tuple)  # (url, size, sha256)

    def to_json(self) -> dict[str, Any]:  # Any: JSON
        return {
            "id": self.id,
            "label": self.label,
            "platform": self.platform,
            "tag": self.tag,
            "size": sum(size for _, size, _ in self.archives),
        }


MODELS: tuple[LocalModel, ...] = (
    LocalModel(
        id="qwen3.5-4b",
        label="Qwen 3.5 4B (compact)",
        summary="Smallest and fastest (75 tok/s here); passes the Stokes tasks with a few "
        "corrected calls. For 4-8 GB GPUs or the CPU.",
        repo="ggml-org/Qwen3.5-4B-GGUF",
        file="Qwen3.5-4B-Q4_K_M.gguf",
        size=3_032_091_584,
        sha256="217002fa8008ef4fc6d548353a3aebef055a96e6ff8e0e2c0953ef8254a89c14",
        licence="Apache-2.0",
        params="4B dense",
        vram=4.5,
        tags=("small",),
    ),
    LocalModel(
        id="qwen3.5-9b",
        label="Qwen 3.5 9B (recommended, 8-16 GB)",
        summary="Passes every Stokes task at 52 tok/s; the choice for 8-16 GB GPUs.",
        repo="unsloth/Qwen3.5-9B-GGUF",
        file="Qwen3.5-9B-Q4_K_M.gguf",
        size=5_680_522_464,
        sha256="03b74727a860a56338e042c4420bb3f04b2fec5734175f4cb9fa853daf52b7e8",
        licence="Apache-2.0",
        params="9B dense",
        vram=7.5,
        recommended=True,
    ),
    LocalModel(
        id="qwen3.5-9b-q8",
        label="Qwen 3.5 9B, 8-bit",
        summary="The 9B with less quantisation; measured no more accurate on the Stokes tasks "
        "and slower (34 tok/s). For comparison.",
        repo="unsloth/Qwen3.5-9B-GGUF",
        file="Qwen3.5-9B-Q8_0.gguf",
        size=9_527_502_048,
        sha256="809626574d0cb43d4becfa56169980da2bb448f2299270f7be443cb89d0a6ae4",
        licence="Apache-2.0",
        params="9B dense",
        vram=11.5,
    ),
    LocalModel(
        id="qwen3.6-35b-a3b",
        label="Qwen 3.6 35B-A3B (most accurate, 16 GB+)",
        summary="Most accurate measured: every Stokes task with no failed call, 45-50 tok/s on "
        "a 20 GB GPU with some experts on the CPU. For 16 GB GPUs and up.",
        repo="ggml-org/Qwen3.6-35B-A3B-GGUF",
        file="Qwen3.6-35B-A3B-Q4_K_M.gguf",
        size=20_542_732_576,
        sha256="f4ffe03c9139e6a905a5d346f77d9fabdd179367c3280dfd005d1e75ca5ed8c8",
        licence="Apache-2.0",
        params="35B MoE, 3B active",
        vram=22.5,
        moe_layers=40,
        tags=("large",),
    ),
)

#: llama.cpp b13171 (2026-12), Windows x64, CUDA 12.4: runs on any NVIDIA driver from 551 on.
RUNTIMES: tuple[RuntimeBuild, ...] = (
    RuntimeBuild(
        id="llama.cpp-win-cuda",
        label="llama.cpp b13171, Windows, NVIDIA CUDA 12.4",
        platform="windows-cuda",
        tag="b13171",
        archives=(
            (
                "https://github.com/ggml-org/llama.cpp/releases/download/b13171/"
                "llama-b13171-bin-win-cuda-12.4-x64.zip",
                377_856_069,
                "eeb76673d161f9711eccc069628d922ed2e21447f9204908a8b51c48bf07207b",
            ),
            (
                "https://github.com/ggml-org/llama.cpp/releases/download/b13171/"
                "cudart-llama-bin-win-cuda-12.4-x64.zip",
                391_443_627,
                "8c79a9b226de4b3cacfd1f83d24f962d0773be79f1e7b75c6af4ded7e32ae1d6",
            ),
        ),
    ),
)


def model(model_id: str) -> LocalModel | None:
    return next((m for m in MODELS if m.id == model_id), None)


def runtime(runtime_id: str) -> RuntimeBuild | None:
    return next((r for r in RUNTIMES if r.id == runtime_id), None)


#: GPU memory from which the 35B-A3B is suggested: its experts that do not fit run on the CPU,
#: and on a 20 GB RTX 4000 Ada it still answered as fast end to end as the 9B (2026-12-14).
MOE_FROM_GIB = 16.0


def runs_on(entry: LocalModel, vram_gib: float | None) -> bool:
    """Whether ``entry`` runs well on a GPU of ``vram_gib``: whole, or a MoE from
    :data:`MOE_FROM_GIB` with its overflowing experts on the CPU."""
    if vram_gib is None:
        return False
    return entry.vram <= vram_gib or (entry.moe_layers > 0 and vram_gib >= MOE_FROM_GIB)


def best_fit(vram_gib: float | None) -> LocalModel:
    """The model to suggest, from the Stokes-task benchmark (2026-12-14, two runs of 13 tasks on
    an RTX 4000 Ada 20 GB; all four passed every task with no false claims): the 35B-A3B from
    16 GB (no failed calls), the 9B from 8 GB (52 tok/s), the 4B below that or without a GPU."""
    by_id = {m.id: m for m in MODELS}
    if vram_gib is None or vram_gib < 8.0:
        return by_id["qwen3.5-4b"]
    if vram_gib >= MOE_FROM_GIB:
        return by_id["qwen3.6-35b-a3b"]
    return by_id["qwen3.5-9b"]
