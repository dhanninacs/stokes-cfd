"""Species and mechanism queries (ADR-0052): what the GUI needs to set up a reacting case.

`species.mechanisms` lists the choices. `species.mechanism` converts one (cached), or the
open project's, and returns its species, molar masses and counts. `species.composition` checks a
composition text against it and returns the mass fractions, so a field can show "sums to 1.000,
mixture 28.9 g/mol" or the reason it cannot be read. None of them mutates the model: the settings
and the boundaries hold the choices, and `solve.configure` and `boundary.set` change them.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from stokes.api.registry import CommandContext, ParamDef, command


def _project_dir(ctx: CommandContext) -> Path | None:
    path = ctx.session.project_path
    if path is None:
        return None
    return path if path.is_dir() else path.parent


def _settings(ctx: CommandContext) -> dict[str, Any]:  # Any: node params
    from stokes.engines.model import SETTINGS_PATH

    project = ctx.session.project
    if project is None:
        return {}
    node = project.find(SETTINGS_PATH)
    return dict(node.params) if node is not None else {}


def _load(ctx: CommandContext, source: str | None, file: str | None) -> Any:  # Any: Mechanism
    from stokes.physics.species import mechanism

    settings = _settings(ctx)
    chosen = source or str(settings.get("mechanism") or "gri30")
    path = file if file is not None else str(settings.get("mechanism_file") or "")
    return mechanism.load(chosen, path, _project_dir(ctx))


@command("species.mechanisms", params=(), mutates=False, requires_project=False)
def species_mechanisms(ctx: CommandContext) -> dict[str, Any]:  # Any: JSON
    """The mechanisms a species case can use, with what each is for."""
    from stokes.physics.species.mechanism import SOURCES

    del ctx
    return {"mechanisms": [{"id": key, "label": label} for key, label in SOURCES.items()]}


@command(
    "species.mechanism",
    params=(
        ParamDef(
            "source",
            "string",
            required=False,
            description="gri30, h2o2 or file; defaults to the open project's setting.",
        ),
        ParamDef(
            "file",
            "string",
            required=False,
            description="With source file: the Cantera YAML file; defaults to the project's.",
        ),
    ),
    mutates=False,
    requires_project=False,
)
def species_mechanism(
    ctx: CommandContext, source: str | None = None, file: str | None = None
) -> dict[str, Any]:  # Any: JSON
    """A mechanism's species (in its order), molar masses in kg/mol, elements and reaction count."""
    return dict(_load(ctx, source, file).summary())


@command(
    "species.composition",
    params=(
        ParamDef("text", "string", description="'SPECIES: fraction' pairs, e.g. 'CH4: 1'."),
        ParamDef(
            "basis",
            "string",
            required=False,
            description="mass or mole; defaults to the project's composition basis.",
        ),
        ParamDef("source", "string", required=False, description="As species.mechanism."),
        ParamDef("file", "string", required=False, description="As species.mechanism."),
    ),
    mutates=False,
    requires_project=False,
)
def species_composition(
    ctx: CommandContext,
    text: str,
    basis: str | None = None,
    source: str | None = None,
    file: str | None = None,
) -> dict[str, Any]:  # Any: JSON
    """The mass fractions a composition text gives, the mixture's molar mass (kg/mol) and its
    canonical text; `species.composition` errors name what is wrong."""
    from stokes.physics.species import composition

    mech = _load(ctx, source, file)
    chosen = basis or str(_settings(ctx).get("composition_basis") or "mass")
    fractions = composition.normalised(text, mech.species, mech.molar_mass(), chosen)
    return {
        "mass_fractions": dict(fractions),
        "molar_mass": composition.mean_molar_mass(fractions, mech.molar_mass()),
        "text": composition.text_of(fractions),
        "basis": chosen,
    }
