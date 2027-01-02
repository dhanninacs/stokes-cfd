"""What each mesh setting is for, and whether the chosen mesher reads it (`mesh.settings`).

For a caller that steers the mesh by itself: it asks what there is to change, changes it, meshes and
looks at `mesh.quality`. The words are the schema's own (`mesh_settings`' ``doc``), so there is one
text for a setting. **Whether a mesher reads one is asked, not listed**: the setting is switched on
in a trial and the same functions that write the case say what becomes of it.
"""

from __future__ import annotations

from typing import Any

from stokes.mesh.errors import MeshInvalid

#: Which part of the mesh a setting is about, in the order the work is done.
SECTIONS: dict[str, tuple[str, ...]] = {
    "mesher": ("mesher", "volume_fill", "filler", "host", "cores", "speed", "max_cells"),
    "domain": ("domain", "domain_part", "box", "margin", "accept_unassigned"),
    "sizes": (
        *("base_size", "surface_size", "fill_growth", "outer_box", "core_rows", "size_rows"),
        *("curvature_angle", "curvature_source", "gap_cells", "part_gap_cells", "triangle_cells"),
        *("smallest_size", "largest_gap", "sticky_gap", "keep_thin_passages", "along_size"),
    ),
    "surface": (
        *("feature_angle", "mark_edges", "shortest_edge", "strict_features", "open_touching"),
        *("surface_step", "surface_step_size", "wrap_gap", "wrap_centre", "wrap_size"),
        *("clean_holes", "clean_pieces"),
        *("fit_passes", "fit_step", "fit_move", "fit_smoothing"),
    ),
    "layers": (
        *("layers", "layer_mode", "first_layer_height", "total_layer_thickness"),
        *("layer_aspect_ratio", "final_ratio", "expansion_ratio", "outer_layers", "outer_ratio"),
        *("layer_fit", "max_layer_step", "layer_exit_angle", "layer_feature_angle"),
        *("min_thickness_ratio", "layer_gap_share", "layer_smoothing", "smoothing_skewness"),
        *("smoothing_angle", "layer_evenness"),
    ),
    "cells": (
        *(
            "cell_finish",
            "improve_mesh",
            "join_bad_cells",
            "sweep_layers",
            "sweep_ratio",
            "sweep_thin",
        ),
    ),
    "bodies": ("separate_bodies", "shared_faces"),
    "2d": ("two_d", "plane", "thickness", "wedge_angle"),
    "checks": ("max_non_ortho", "max_skewness", "mesh_check", "stop_after"),
}

_LAYERED = ("total", "first_and_total")
#: A setting that counts only beside another one: what has to be on.
NEEDS: dict[str, dict[str, Any]] = {
    "curvature_source": {"curvature_angle": 15.0},
    "smallest_size": {"curvature_angle": 15.0},
    "size_rows": {"curvature_angle": 15.0},
    "largest_gap": {"gap_cells": 3},
    "sticky_gap": {"gap_cells": 3},
    "shortest_edge": {"mark_edges": True},
    "surface_step_size": {"surface_step": "remesh"},
    "wrap_gap": {"surface_step": "wrap"},
    "wrap_centre": {"surface_step": "wrap", "wrap_size": [0.01, 0.01, 0.01]},
    "wrap_size": {"surface_step": "wrap"},
    "join_bad_cells": {"improve_mesh": True},
    "clean_holes": {"surface_step": "clean"},
    "clean_pieces": {"surface_step": "clean"},
    "first_layer_height": {"layers": 3, "layer_mode": "first_height"},
    "total_layer_thickness": {"layers": 3, "layer_mode": "total"},
    "layer_aspect_ratio": {"layers": 3, "layer_mode": "aspect_ratio"},
    "final_ratio": {"layers": 3, "layer_mode": "final_ratio"},
    "outer_ratio": {"layers": 3, "outer_layers": 2},
    "smoothing_skewness": {"layer_smoothing": "limits"},
    "smoothing_angle": {"layer_smoothing": "limits"},
    "layer_evenness": {"layer_smoothing": "limits"},
    "layer_gap_share": {"layer_smoothing": "limits"},
    "core_rows": {"cell_finish": "hex_core"},
}

_NO_SHAPE = ("blockmesh", "file")
#: Settings outside `stokes.mesh.controls`, and the meshers that read them.
_ONLY: dict[str, tuple[str, ...]] = {
    "speed": ("snappy",),
    "min_thickness_ratio": ("snappy",),
    "layer_feature_angle": ("snappy",),
    "final_ratio": ("snappy", "gmsh", "filled"),
    "feature_angle": ("snappy", "polyhex", "gmsh", "filled"),
    "margin": ("blockmesh", "snappy"),
}
_CFMESH = ("cfmesh", "cfmesh_tet", "cfmesh_poly", "polyhex")
_ONLY |= {"separate_bodies": (*_CFMESH, "swept"), "shared_faces": (*_CFMESH, "filled")}
_NEEDS_SHAPE = ("surface_size", "layers", "layer_mode", "expansion_ratio", "first_layer_height")

#: What people ask for, and the settings that answer it, most useful first.
WISHES: dict[str, tuple[str, ...]] = {
    "fewer cells": ("base_size", "surface_size", "volume_fill", "fill_growth", "sweep_layers"),
    "more cells": ("base_size", "surface_size", "gap_cells", "curvature_angle"),
    "narrow gaps": ("gap_cells", "part_gap_cells", "keep_thin_passages", "smallest_size"),
    "curved walls": ("curvature_angle", "curvature_source", "volume_fill", "mesher"),
    "sharp edges": ("mark_edges", "feature_angle", "strict_features", "shortest_edge"),
    "wall resolution": ("layers", "first_layer_height", "layer_mode", "expansion_ratio"),
    "y+": ("first_layer_height", "layer_mode", "layers"),
    "missing layers": ("layer_fit", "layer_gap_share", "layer_exit_angle", "max_layer_step"),
    "bad cells": (
        "improve_mesh",
        "join_bad_cells",
        "surface_step",
        "layer_smoothing",
        "max_non_ortho",
    ),
    "wheel on the ground": ("wrap_size", "wrap_centre", "wrap_gap", "surface_step"),
    "leaky surface": ("surface_step", "wrap_gap", "clean_holes", "surface_step_size"),
    "speed": ("cores", "speed", "base_size", "mesh_check"),
    "heat": ("shared_faces", "separate_bodies", "layers"),
}


#: Words that are in nearly every wish.
_PLAIN = {"cell", "wall", "surface"}


def _stem(word: str) -> str:
    word = word.strip(".,?!")
    return word.rstrip("s").rstrip("y") if len(word) > 3 else word


def section_of(name: str) -> str:
    return next((title for title, names in SECTIONS.items() if name in names), "other")


def reads(mesher: str, name: str, defaults: dict[str, Any]) -> bool:
    """Whether this mesher does anything with the setting, with what it `NEEDS` switched on."""
    if name in _ONLY:
        return mesher in _ONLY[name]
    if name in _NEEDS_SHAPE:
        return mesher not in _NO_SHAPE
    if name in ("base_size", "max_cells", "cores", "domain", "two_d"):
        return mesher != "file"
    spec = _control(name)
    if spec is None:
        return True
    from stokes.mesh.controls import controls_of, refuse_unsupported

    needed = NEEDS.get(name, {})
    if name == "core_rows" and mesher == "filled":
        needed = {}
    plain = {**defaults, "mesher": mesher}
    for value in _tries(spec, defaults):
        try:
            off = controls_of(plain)
            without = controls_of({**plain, **needed})
            with_it = controls_of({**plain, **needed, name: value})
            refuse_unsupported(mesher, {k: v for k, v in with_it.items() if off.get(k) != v})
        except MeshInvalid:
            continue
        if with_it != without:
            return True
    return False


def _control(name: str) -> Any:  # Any: ParamSpec or None
    from stokes.mesh.controls import control_specs

    return next((spec for spec in control_specs() if spec.name == name), None)


def _tries(spec: Any, defaults: dict[str, Any]) -> list[Any]:  # Any: ParamSpec, stored values
    """Values that are not the one a setting starts with."""
    if spec.kind == "bool":
        return [not spec.default]
    if spec.kind == "enum":
        return [c for c in spec.choices if c != spec.default]
    if spec.kind == "vector":
        return [[1.0, 1.0, 1.0]]
    if spec.kind == "quantity":
        return [0.1 * float(defaults.get("base_size") or 0.005)]
    return [int(spec.default or 0) + 2] if spec.kind == "int" else [0.5]


def wished(about: str) -> list[str]:
    """The settings that answer a wish in plain words, best first; empty when no word fits."""
    words = {_stem(w) for w in about.lower().replace("-", " ").split()}
    found: dict[str, float] = {}
    for wish, names in WISHES.items():
        asked = {_stem(w) for w in wish.split()}
        shared = words & asked
        if shared <= _PLAIN and shared != asked:
            continue  # "cells" alone says nothing
        for rank, name in enumerate(names):
            worth = len(shared) / len(asked) - 0.01 * rank
            found[name] = max(found.get(name, 0.0), worth)
    return sorted(found, key=lambda name: -found[name])


def explain(
    values: dict[str, Any],  # Any: the settings node's stored values
    mesher: str,
    about: str = "",
    everything: bool = False,
) -> list[dict[str, Any]]:  # Any: JSON
    """One row for each setting this mesher reads (or every one), in the order of the work, or best
    match first when ``about`` says what is wanted."""
    from stokes.model import registry

    specs = {p.name: p for p in registry.get("mesh_settings").params if not p.hidden}

    def plain(value: Any) -> Any:  # Any: a stored parameter
        return getattr(value, "value", value)

    defaults = {name: plain(spec.default) for name, spec in specs.items()}
    order = [name for names in SECTIONS.values() for name in names if name in specs]
    order += [name for name in specs if name not in order]
    if about.strip():
        order = _matching(about, order, specs)
    rows = []
    for name in order:
        spec = specs[name]
        used = reads(mesher, name, defaults)
        if not used and not everything:
            continue
        value = plain(values.get(name, spec.default))
        if spec.kind == "vector":  # stored as its three components
            start = zip("xyz", spec.default, strict=True)
            value = tuple(plain(values.get(f"{name}.{axis}", zero)) for axis, zero in start)
        row: dict[str, Any] = {
            "name": name,
            "label": spec.label,
            "section": section_of(name),
            "value": value,
            "default": defaults[name],
            "changed": value != defaults[name],
            "effect": spec.doc,
        }
        if spec.dimension:
            row["dimension"] = spec.dimension
        if spec.choices:
            row["choices"] = list(spec.choices)
        if needs := NEEDS.get(name):
            row["needs"] = needs
        if everything:
            row["read"] = used
        rows.append(row)
    return rows


def _matching(about: str, order: list[str], specs: dict[str, Any]) -> list[str]:  # Any: ParamSpec
    """The wished-for settings first, then those whose own words have what was asked about."""
    first = [name for name in wished(about) if name in specs]
    words = [
        w for w in about.lower().replace("_", " ").split() if len(w) > 2 and _stem(w) not in _PLAIN
    ]

    def hits(name: str) -> int:
        spec = specs[name]
        text = f"{name.replace('_', ' ')} {spec.label} {spec.doc}".lower()
        return sum(w in text for w in words)

    rest = [name for name in order if name not in first and hits(name)]
    return [*first, *sorted(rest, key=lambda name: -hits(name))]
