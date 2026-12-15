"""The user's own materials (ADR-0018 decision 4): one record file each (``exchange``) in
``<Stokes home>/materials``, offered to every project through the same search as the libraries.

The files are the user's and may be edited or copied in by hand, so each is read as untrusted
input; one that does not parse is left out of a search with a log line, and named when asked for
directly. Names are node names, which are safe file names but for Windows' device names.

Import rule: numpy (through ``evaluate``), ``stokes.workspace``'s home folder and file writer, and
this package.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

from stokes.errors import StokesError
from stokes.log import fields, get_logger
from stokes.model.schema import NAME_RE
from stokes.physics.materials import exchange
from stokes.physics.materials.errors import FluidUnknown, MaterialsError
from stokes.physics.materials.evaluate import (
    State,
    definition_from_entry,
    evaluate_all,
    molar_mass_of,
)
from stokes.physics.materials.model import KIND_PROPERTIES
from stokes.physics.materials.providers.base import (
    Availability,
    LibraryInfo,
    LibraryRecord,
    PropertyGrid,
    rank,
)

if TYPE_CHECKING:
    from stokes.physics.materials.methods import Array

NAME = "user_library"
FOLDER = "materials"
MAX_FILES = 2000
_DEVICES = frozenset(
    {"con", "prn", "aux", "nul", *(f"{d}{n}" for d in ("com", "lpt") for n in range(1, 10))}
)
log = get_logger(__name__)


class LibraryNameTaken(MaterialsError):
    """The personal library already has a material of that name."""

    code = "materials.name_taken"


def folder() -> Path:
    from stokes.workspace.merge import stokes_home

    return stokes_home() / FOLDER


def path_of(name: str) -> Path:
    """The file of the saved material ``name``; a name that is not one is refused."""
    if not NAME_RE.match(name) or len(name) > 100 or name.casefold() in _DEVICES:
        raise MaterialsError(
            f"{name[:100]!r} cannot name a saved material: use letters, digits and underscores",
            details={"name": name[:100]},
        )
    return folder() / f"{name}.json"


def read(name: str) -> dict[str, Any]:  # Any: JSON
    """The raw record of a saved material; ``exchange.parse`` checks it."""
    path = path_of(name)
    if not path.is_file():
        raise FluidUnknown(
            f"your library has no material {name!r}; see material.library_search",
            details={"provider": NAME, "fluid": name},
        )
    return _load(path)


def _load(path: Path) -> dict[str, Any]:  # Any: raw JSON
    with path.open("rb") as handle:
        raw = exchange.load_text(handle.read(exchange.MAX_BYTES + 1))
    if not isinstance(raw, dict):
        raise exchange.RecordInvalid(f"{path.name} is not a material record")
    return raw


def save(name: str, record: dict[str, Any], *, overwrite: bool) -> Path:  # Any: JSON
    from stokes.workspace.files import write_file

    path = path_of(name)
    if path.exists() and not overwrite:
        raise LibraryNameTaken(
            f"your library already has {name!r}; choose another name, or overwrite it",
            details={"name": name},
        )
    write_file(path, {**record, "name": name})
    return path


def remove(name: str) -> None:
    path = path_of(name)
    if not path.is_file():
        raise FluidUnknown(f"your library has no material {name!r}", details={"fluid": name})
    path.unlink()


def _saved() -> list[tuple[str, exchange.Parsed]]:
    home = folder()
    found: list[tuple[str, exchange.Parsed]] = []
    for path in sorted(home.glob("*.json"))[:MAX_FILES] if home.is_dir() else []:
        try:
            path_of(path.stem)
            found.append((path.stem, exchange.parse(_load(path))))
        except (StokesError, OSError) as exc:
            log.warning("saved material not read", extra=fields(file=path.name, error=str(exc)))
    return found


def _state(parsed: exchange.Parsed) -> State:
    definitions = {p: definition_from_entry(p, e) for p, e in parsed.properties.items()}
    numbers = {key: float(parsed.params[key]) for key in exchange.STATE_KEYS}
    return State(kind=parsed.kind, molar_mass=molar_mass_of(definitions), **numbers)


def _record(name: str, parsed: exchange.Parsed) -> LibraryRecord:
    state = _state(parsed)
    return LibraryRecord(
        provider=NAME,
        fluid=name,
        name=name,
        kind=parsed.kind,
        formula=str(parsed.params["formula"]),
        cas=str(parsed.params["cas"]),
        T_min=state.T_min,
        T_max=state.T_max,
        molar_mass=state.molar_mass or None,
        properties={prop: prop in parsed.properties for prop in KIND_PROPERTIES["fluid"][:4]},
        extra={"description": str(parsed.params["description"])},
    )


class UserLibraryProvider:
    """The ``user_library`` provider: always available, empty until something is saved."""

    name = NAME

    def available(self) -> Availability:
        return Availability(self.name, True, version=str(exchange.VERSION))

    def search(self, query: str, kind: str = "any") -> list[LibraryRecord]:
        folded = query.strip().casefold()
        records = [_record(name, parsed) for name, parsed in _saved()]
        return [r for r in records if kind in ("any", r.kind) and rank(r, folded) is not None]

    def info(
        self,
        fluid: str,
        composition: str = "",
        basis: str = "",
        *,
        T_ref: float = 300.0,  # noqa: N803 - the protocol's name
        p_ref: float = 101325.0,
        phase: str = "auto",
    ) -> LibraryInfo:
        parsed = exchange.parse(read(fluid))
        grid = self.evaluate(fluid, "", "", "auto", np.array([T_ref]), p_ref)
        return LibraryInfo(
            record=_record(fluid, parsed),
            limits={key: parsed.params[key] for key in exchange.STATE_KEYS},
            detail={
                "description": parsed.params["description"],
                "phase": parsed.params["phase"],
                "methods": parsed.properties,
                "values_at_ref": {k: first(v) for k, v in grid.values.items()},
            },
        )

    def evaluate(
        self,
        fluid: str,
        composition: str,
        basis: str,
        phase: str,
        t: Array,
        p: float,
    ) -> PropertyGrid:
        parsed = exchange.parse(read(fluid))
        definitions = {k: definition_from_entry(k, e) for k, e in parsed.properties.items()}
        pressures = np.full_like(t, p)
        values = evaluate_all(definitions, _state(parsed), list(definitions), t, pressures)
        return PropertyGrid(t=t, p=p, values=values, missing=[])


def first(values: Array) -> float | None:
    """The first value of a grid, null when it has none; an anisotropic conductivity's mean."""
    flat = values if values.ndim == 1 else values.mean(axis=0)
    return float(flat[0]) if np.isfinite(flat[0]) else None
