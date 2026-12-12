"""A reaction mechanism, converted for the engine and cached (ADR-0052 decision 2).

The conversion runs in the materials worker (``stokes.physics.materials.mechanism_convert``). This
module chooses the source, reads a user's file within limits, and keeps the result. A user's file
is read here and its text is sent to the worker, so the worker never opens a path a user typed.
It must be a Cantera YAML file (``.yaml`` or ``.yml``) of at most 4 MiB, inside the project folder
or the user's home.

The cache is keyed by the source and, for a file, its resolved path, size and modification time. A
GRI-Mech conversion takes about a second (the Sutherland fit is 53 species at 45 temperatures), and
every snapshot of a reacting case asks for it.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from stokes.errors import StokesError

#: The mechanisms a user can choose (ADR-0052 decision 2), with what each is for.
SOURCES: dict[str, str] = {
    "gri30": "GRI-Mech 3.0: methane and natural gas (53 species, 325 reactions)",
    "h2o2": "Hydrogen-oxygen (10 species, 29 reactions)",
    "file": "A Cantera YAML mechanism file",
}
FILE_SUFFIXES = (".yaml", ".yml")
MAX_FILE_BYTES = 4 * 1024 * 1024
CONVERT_TIMEOUT = 300.0
_CACHE_SIZE = 8


class MechanismInvalid(StokesError):
    """A mechanism that cannot be had: an unknown source, a file that cannot be read, or one
    Cantera cannot load."""

    code = "species.mechanism"


@dataclass(frozen=True)
class Mechanism:
    """A converted mechanism: what the GUI lists and what the case writer needs."""

    source: str
    label: str
    species: tuple[str, ...]
    #: kg/mol, in the order of `species`.
    molar_masses: tuple[float, ...]
    elements: tuple[str, ...]
    reactions: int
    #: The three files `chemkinToFoam` reads.
    chemkin: str = field(repr=False)
    thermo: str = field(repr=False)
    transport: str = field(repr=False)
    digest: str = ""
    warnings: tuple[str, ...] = ()
    #: Kelvin: the lowest and highest temperature every species' thermo covers; (0, 0) unknown.
    temperature_range: tuple[float, float] = (0.0, 0.0)

    def molar_mass(self) -> dict[str, float]:
        """Molar mass by species, kg/mol."""
        return dict(zip(self.species, self.molar_masses, strict=True))

    def summary(self) -> dict[str, Any]:  # Any: JSON
        """What `species.mechanism` returns: everything but the file texts."""
        return {
            "source": self.source,
            "label": self.label,
            "species": list(self.species),
            "molar_masses": list(self.molar_masses),
            "elements": list(self.elements),
            "reactions": self.reactions,
            "digest": self.digest,
            "warnings": list(self.warnings),
            "temperature_range": list(self.temperature_range),
        }


_cache: dict[tuple[Any, ...], Mechanism] = {}
_lock = threading.Lock()


def resolve_file(file_path: str, project_dir: Path | None) -> Path:
    """The mechanism file, resolved and checked: YAML inside the project or the home folder."""
    if not file_path.strip():
        raise MechanismInvalid("the mechanism is a file, but no file is named")
    path = Path(file_path).expanduser()
    if not path.is_absolute() and project_dir is not None:
        path = project_dir / path
    path = path.resolve()
    if path.suffix.lower() not in FILE_SUFFIXES:
        raise MechanismInvalid(
            f"a mechanism file is Cantera YAML ({', '.join(FILE_SUFFIXES)}); got {path.name!r}"
        )
    roots = [Path.home().resolve()] + ([project_dir.resolve()] if project_dir else [])
    if not any(path.is_relative_to(root) for root in roots):
        raise MechanismInvalid(
            "a mechanism file must be inside the project folder or your home folder",
            details={"path": str(path)},
        )
    if not path.is_file():
        raise MechanismInvalid(f"the mechanism file {path.name!r} does not exist")
    if path.stat().st_size > MAX_FILE_BYTES:
        raise MechanismInvalid(f"a mechanism file is at most {MAX_FILE_BYTES // (1024 * 1024)} MiB")
    return path


def load(source: str, file_path: str = "", project_dir: Path | None = None) -> Mechanism:
    """The converted mechanism for a source, from the cache when it is there."""
    if source not in SOURCES:
        raise MechanismInvalid(
            f"{source!r} is not a mechanism; choose one of {', '.join(SOURCES)}",
            details={"source": source},
        )
    text: str | None = None
    key: tuple[Any, ...] = (source,)
    if source == "file":
        path = resolve_file(file_path, project_dir)
        stat = path.stat()
        key = (source, str(path), stat.st_size, stat.st_mtime_ns)
    with _lock:
        found = _cache.get(key)
    if found is not None:
        return found
    if source == "file":
        text = path.read_text(encoding="utf-8", errors="strict")
    mechanism = _convert(source, text)
    with _lock:
        if len(_cache) >= _CACHE_SIZE:
            _cache.pop(next(iter(_cache)))
        _cache[key] = mechanism
    return mechanism


def _convert(source: str, text: str | None) -> Mechanism:
    from stokes.physics.materials import worker

    try:
        reply = worker.request(
            {"type": "mechanism", "source": source, "text": text}, timeout=CONVERT_TIMEOUT
        )
    except StokesError as exc:
        raise MechanismInvalid(f"the mechanism could not be converted: {exc.message}") from exc
    return Mechanism(
        source=source,
        label=str(reply["label"]),
        species=tuple(str(s) for s in reply["species"]),
        molar_masses=tuple(float(w) for w in reply["molar_masses"]),
        elements=tuple(str(e) for e in reply["elements"]),
        reactions=int(reply["reactions"]),
        chemkin=str(reply["chemkin"]),
        thermo=str(reply["thermo"]),
        transport=str(reply["transport"]),
        digest=str(reply["digest"]),
        warnings=tuple(str(w) for w in reply.get("warnings", ())),
        temperature_range=_range(reply.get("temperature_range")),
    )


def _range(value: Any) -> tuple[float, float]:  # Any: the worker's JSON
    """The worker's temperature range, or (0, 0), unknown, when it sent none usable."""
    if isinstance(value, list | tuple) and len(value) == 2:
        low, high = float(value[0]), float(value[1])
        if 0.0 <= low < high < 1e6:
            return (low, high)
    return (0.0, 0.0)
