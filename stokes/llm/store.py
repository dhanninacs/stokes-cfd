"""Where local models and the runtime live, and how they arrive (ADR-0056).

Everything is per user, outside every project: `%LOCALAPPDATA%/Stokes/assistant` on Windows,
`~/.local/share/stokes/assistant` elsewhere, or `STOKES_ASSISTANT_DIR`. A download streams to a
`.part` file, is hashed as it goes and is renamed only when its size and SHA-256 match the
catalogue; anything else is deleted. Hosts are limited to Hugging Face and GitHub (and their
download CDNs) over HTTPS, redirects included.

Import rule: stdlib only.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import sys
import threading
import urllib.parse
import urllib.request
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from stokes.errors import StokesError
from stokes.llm.catalogue import LocalModel, RuntimeBuild

#: Host names (or their parent domains) a download may come from or be redirected to.
ALLOWED_DOMAINS = ("huggingface.co", "hf.co", "github.com", "githubusercontent.com")
CHUNK = 4 * 1024 * 1024
MAX_UNPACKED = 4 * 1024**3

Progress = Callable[[int, int], None]


class AssistantError(StokesError):
    code = "assistant.error"


class DownloadFailed(AssistantError):
    code = "assistant.download_failed"


class DownloadCancelled(AssistantError):
    code = "assistant.download_cancelled"


def root() -> Path:
    override = os.environ.get("STOKES_ASSISTANT_DIR")
    if override:
        return Path(override)
    if sys.platform == "win32" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "Stokes" / "assistant"
    return Path.home() / ".local" / "share" / "stokes" / "assistant"


def model_path(entry: LocalModel) -> Path:
    return root() / "models" / entry.file


def runtime_dir(build: RuntimeBuild) -> Path:
    return root() / "runtime" / build.id


def server_program(build: RuntimeBuild) -> Path | None:
    """The `llama-server` of a downloaded runtime, or None."""
    name = "llama-server.exe" if sys.platform == "win32" else "llama-server"
    folder = runtime_dir(build)
    if not folder.is_dir():
        return None
    found = sorted(folder.rglob(name))
    return found[0] if found else None


def installed(entry: LocalModel) -> bool:
    path = model_path(entry)
    return path.is_file() and path.stat().st_size == entry.size


def _allowed(url: str) -> bool:
    parts = urllib.parse.urlsplit(url)
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and any(
        host == d or host.endswith("." + d) for d in ALLOWED_DOMAINS
    )


def fetch(
    url: str,
    target: Path,
    size: int,
    sha256: str,
    *,
    progress: Progress | None = None,
    cancel: threading.Event | None = None,
    timeout: float = 60.0,
) -> Path:
    """Stream ``url`` to ``target``, refusing a wrong host, size or digest."""
    if not _allowed(url):
        raise DownloadFailed(f"refusing a download from {url!r}", details={"url": url})
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    request = urllib.request.Request(url, headers={"User-Agent": "stokes-assistant"})  # noqa: S310 - https, checked host
    digest = hashlib.sha256()
    done = 0
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - https, checked host
            if not _allowed(response.geturl()):
                raise DownloadFailed("the download was redirected to an unexpected host")
            with part.open("wb") as out:
                while True:
                    if cancel is not None and cancel.is_set():
                        raise DownloadCancelled("the download was cancelled")
                    chunk = response.read(CHUNK)
                    if not chunk:
                        break
                    done += len(chunk)
                    if done > size:
                        raise DownloadFailed("the download is larger than the catalogue says")
                    digest.update(chunk)
                    out.write(chunk)
                    if progress is not None:
                        progress(done, size)
    except OSError as exc:
        part.unlink(missing_ok=True)
        raise DownloadFailed(f"the download failed: {exc}") from exc
    except AssistantError:
        part.unlink(missing_ok=True)
        raise
    if done != size or digest.hexdigest() != sha256:
        part.unlink(missing_ok=True)
        raise DownloadFailed(
            "the file does not match the catalogue's size and SHA-256, so it was deleted",
            details={"expected": sha256, "got": digest.hexdigest(), "bytes": done},
        )
    part.replace(target)
    return target


def download_model(
    entry: LocalModel, *, progress: Progress | None = None, cancel: threading.Event | None = None
) -> Path:
    return fetch(
        entry.url, model_path(entry), entry.size, entry.sha256, progress=progress, cancel=cancel
    )


def _extract(archive: Path, folder: Path) -> None:
    base = folder.resolve()
    with zipfile.ZipFile(archive) as zf:
        members = zf.infolist()
        if sum(m.file_size for m in members) > MAX_UNPACKED:
            raise DownloadFailed("the runtime archive would unpack too large")
        for member in members:
            name = member.filename
            if name.startswith(("/", "\\")) or ":" in name or ".." in Path(name).parts:
                raise DownloadFailed(f"the runtime archive has an unsafe path: {name!r}")
            if (member.external_attr >> 16) & 0o170000 == 0o120000:
                raise DownloadFailed(f"the runtime archive has a link: {name!r}")
        zf.extractall(base)


def download_runtime(
    build: RuntimeBuild, *, progress: Progress | None = None, cancel: threading.Event | None = None
) -> Path:
    """Fetch and unpack every archive of ``build``; return its `llama-server`."""
    total = sum(size for _, size, _ in build.archives)
    folder = runtime_dir(build)
    staging = folder.with_name(folder.name + ".staging")
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    before = 0
    try:
        for url, size, sha in build.archives:

            def step(done: int, _size: int, offset: int = before) -> None:
                if progress is not None:
                    progress(offset + done, total)

            archive = fetch(
                url,
                staging / Path(urllib.parse.urlsplit(url).path).name,
                size,
                sha,
                progress=step,
                cancel=cancel,
            )
            _extract(archive, staging)
            archive.unlink()
            before += size
        shutil.rmtree(folder, ignore_errors=True)
        staging.replace(folder)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    program = server_program(build)
    if program is None:
        raise DownloadFailed("the runtime archive has no llama-server")
    return program


def remove_model(entry: LocalModel) -> bool:
    path = model_path(entry)
    existed = path.exists()
    path.unlink(missing_ok=True)
    path.with_name(path.name + ".part").unlink(missing_ok=True)
    return existed


def disk_free() -> int:
    folder = root()
    probe = folder if folder.exists() else folder.anchor or Path.home()
    return int(shutil.disk_usage(probe).free)


def describe(entry: LocalModel) -> dict[str, Any]:  # Any: JSON
    return {**entry.to_json(), "installed": installed(entry), "path": str(model_path(entry))}
