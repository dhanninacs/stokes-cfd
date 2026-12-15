"""One material as a JSON record: what ``material.export`` writes, ``material.import`` reads and the
personal library keeps (ADR-0018 decision 9).

::

    {"format": "stokes.material", "version": 1, "name": "ketchup", "kind": "fluid",
     "phase": "auto", "description": "...", "formula": "", "cas": "",
     "state": {"T_ref": 300.0, "p_ref": 101325.0, "T_min": 280.0, "T_max": 350.0},
     "origin": {"provider": "none", "fluid": ""},
     "properties": {"density": {"method": "constant", "value": 1100.0}, ...}}

Every number is SI (an expression is written as the value it has), and a property holds its
method's own parameters and its validity range only. **A record is untrusted input**: it comes from
a file somebody sent. :func:`parse` takes plain JSON data, checks sizes, types, finiteness, names
and the method catalogue, evaluates nothing from it as text, and returns only what it knows; the
material it makes is the user's own (``source: user``), with the fits' provenance left behind.

Import rule: ``stokes.model`` and this package; numpy only inside :func:`parse` (through
``evaluate``).
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from stokes.errors import StokesError
from stokes.physics.materials.errors import MaterialsError
from stokes.physics.materials.model import KIND_PROPERTIES, MATERIAL_KINDS, PHASES

if TYPE_CHECKING:
    from stokes.model.nodes import Node

FORMAT = "stokes.material"
VERSION = 1
MAX_BYTES = 1024 * 1024
MAX_TEXT = 2000
MAX_ARRAY = 1000
STATE_KEYS: tuple[str, ...] = ("T_ref", "p_ref", "T_min", "T_max")
TEXT_KEYS: tuple[str, ...] = ("description", "formula", "cas")
RANGE_KEYS: tuple[str, ...] = ("valid_min", "valid_max")

Json = dict[str, Any]  # Any: JSON


class RecordInvalid(MaterialsError):
    """A material file or record that is not one, or that holds something a material cannot."""

    code = "materials.record_invalid"


@dataclass(frozen=True)
class Parsed:
    """A checked record, ready for ``authoring.create_command``."""

    name: str
    kind: str
    params: Json
    properties: dict[str, Json] = field(default_factory=dict)
    origin: dict[str, str] = field(default_factory=dict)


def _bad(message: str, **details: Any) -> RecordInvalid:  # Any: JSON
    return RecordInvalid(f"not a usable material record: {message}", details=details)


# ---------------------------------------------------------------- writing


def record_of(material: Node) -> Json:
    """The record of a ``material`` node."""
    from stokes.model.nodes import QuantityValue
    from stokes.physics.materials.catalogue import method

    def plain(value: Any) -> Any:  # Any: a stored parameter value, JSON
        return float(value.value) if isinstance(value, QuantityValue) else value

    properties: dict[str, Json] = {}
    for kind in KIND_PROPERTIES[str(material.params.get("kind"))]:
        child = material.child(kind)
        if child is None or child.type != "property":
            raise _bad(f"{material.name} has no {kind} property", property=kind)
        chosen = str(child.params.get("method"))
        entry: Json = {"method": chosen}
        for name in method(kind, chosen).param_names:
            if child.params.get(name) is not None:
                entry[name] = plain(child.params[name])
        for name in RANGE_KEYS:
            if plain(child.params.get(name)):
                entry[name] = plain(child.params[name])
        properties[kind] = entry
    return {
        "format": FORMAT,
        "version": VERSION,
        "name": material.name,
        "kind": str(material.params.get("kind")),
        "phase": str(material.params.get("phase") or "auto"),
        **{key: str(material.params.get(key) or "") for key in TEXT_KEYS},
        "state": {key: plain(material.params.get(key)) for key in STATE_KEYS},
        "origin": {
            key: str(material.params.get(key) or "") for key in ("provider", "fluid", "composition")
        },
        "properties": properties,
    }


def text_of(record: Json) -> str:
    return json.dumps(record, indent=2, ensure_ascii=False, allow_nan=False) + "\n"


# ---------------------------------------------------------------- reading


def load_text(data: bytes) -> Any:  # Any: raw JSON, checked by `parse`
    """The JSON of a record file: size-limited UTF-8, no NaN or Infinity."""

    def refuse(token: str) -> None:
        raise _bad(f"it holds {token}")

    if len(data) > MAX_BYTES:
        raise _bad(f"{len(data)} bytes; the limit is {MAX_BYTES}")
    try:
        return json.loads(data.decode("utf-8-sig"), parse_constant=refuse)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise _bad("it is not JSON text") from exc


def _number(value: Any, where: str) -> float:  # Any: raw JSON
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise _bad(f"{where} must be a number (SI)", at=where)
    try:
        number = float(value)
    except OverflowError as exc:
        raise _bad(f"{where} is out of range", at=where) from exc
    if not math.isfinite(number):
        raise _bad(f"{where} is not finite", at=where)
    return number


def _text(value: Any, where: str) -> str:  # Any: raw JSON
    if not isinstance(value, str) or len(value) > MAX_TEXT:
        raise _bad(f"{where} must be text of at most {MAX_TEXT} characters", at=where)
    return "".join(c for c in value if c == "\n" or c.isprintable())


def _property(kind: str, material_kind: str, raw: Any) -> Json:  # Any: raw JSON
    from stokes.model.schema import registry
    from stokes.physics.materials import catalogue

    if not isinstance(raw, dict) or not isinstance(raw.get("method"), str):
        raise _bad(f"{kind} must be an object with a method", property=kind)
    spec = catalogue.method(kind, raw["method"])
    catalogue.check_choice(spec, material_kind)
    unknown = sorted(str(k) for k in set(raw) - {"method", *RANGE_KEYS, *spec.param_names})
    if unknown:
        raise _bad(f"{kind} {spec.id} does not take {', '.join(unknown)[:200]}", property=kind)
    entry: Json = {"method": spec.id}
    node_spec = registry.get("property")
    for name in (*spec.param_names, *RANGE_KEYS):
        if name not in raw:
            continue
        value, where = raw[name], f"{kind}.{name}"
        expected = node_spec.param(name).kind
        if expected == "array":
            if not isinstance(value, list) or len(value) > MAX_ARRAY:
                raise _bad(f"{where} must be a list of at most {MAX_ARRAY} numbers", at=where)
            entry[name] = [_number(v, where) for v in value]
        elif expected == "int":
            number = _number(value, where)
            if not number.is_integer() or abs(number) > MAX_ARRAY:
                raise _bad(f"{where} must be a whole number", at=where)
            entry[name] = int(number)
        else:
            entry[name] = _number(value, where)
    return entry


def parse(raw: Any) -> Parsed:  # Any: untrusted JSON
    """The checked content of a record, or :class:`RecordInvalid` (or the catalogue's own
    refusal) naming what is wrong with it."""
    from stokes.physics.materials.evaluate import State, definition_from_entry, resolve
    from stokes.physics.materials.evaluate import molar_mass_of as molar_mass

    if not isinstance(raw, dict) or raw.get("format") != FORMAT:
        raise _bad(f'it needs "format": "{FORMAT}"')
    if raw.get("version") != VERSION:
        raise _bad(
            f"its version is {str(raw.get('version'))[:20]}; this Stokes reads version {VERSION}"
        )
    kind = raw.get("kind")
    if kind not in MATERIAL_KINDS:
        raise _bad(f"kind must be one of {', '.join(MATERIAL_KINDS)}")
    phase = raw.get("phase", "auto")
    if phase not in PHASES:
        raise _bad(f"phase must be one of {', '.join(PHASES)}")
    state = raw.get("state")
    if not isinstance(state, dict):
        raise _bad("it needs a state")
    numbers = {key: _number(state.get(key), f"state.{key}") for key in STATE_KEYS}
    if not (0 < numbers["T_min"] < numbers["T_max"] and numbers["T_ref"] > 0 < numbers["p_ref"]):
        raise _bad("its state needs 0 < T_min < T_max and a positive T_ref and p_ref")
    held = raw.get("properties")
    if not isinstance(held, dict) or set(held) != set(KIND_PROPERTIES[kind]):
        raise _bad(f"a {kind} has exactly {', '.join(KIND_PROPERTIES[kind])}")
    properties = {p: _property(p, kind, held[p]) for p in KIND_PROPERTIES[kind]}
    definitions = {p: definition_from_entry(p, entry) for p, entry in properties.items()}
    whole = State(kind=kind, molar_mass=molar_mass(definitions), **numbers)
    try:
        for definition in definitions.values():
            resolve(definition, whole)
    except StokesError as exc:
        raise _bad(exc.message, **(exc.details or {})) from exc
    origin = raw.get("origin")
    return Parsed(
        name=_text(raw.get("name", "material"), "name"),
        kind=kind,
        params={
            "kind": kind,
            "source": "user",
            "provider": "none",
            "phase": phase,
            **{key: _text(raw.get(key, ""), key) for key in TEXT_KEYS},
            **numbers,
        },
        properties=properties,
        origin={
            key: _text(origin[key], f"origin.{key}")
            for key in ("provider", "fluid", "composition")
            if isinstance(origin, dict) and key in origin
        },
    )
