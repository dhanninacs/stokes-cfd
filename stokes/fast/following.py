"""What the preview runs when it follows the solve's turbulence model (ADR-0047 addendum 8,
decisions 41 and 42): ``follow``.

With ``turbulence`` left at ``auto`` the preview reads the model the solve is set to
(``/solver/settings``, ``turbulence``) and maps it onto what the lattice can carry:

* laminar: the laminar lattice, which the cell Reynolds number alone raises to the LES when the
  cells cannot hold the flow (``stokes.fast.lattice.scaling_for``);
* every RANS model: Spalart-Allmaras with the wall model, the status naming both models ("the solve
  uses kOmegaSST; the preview runs Spalart-Allmaras"). Only SpalartAllmaras itself is the solve's
  own model; the Reynolds-stress models (LRR, SSG), v2f, kkLOmega and the rest are the ones addendum
  4's table refuses, and the preview says it is *not* the solve's model;
* LES: the closure the lattice has by that name (Smagorinsky, WALE), else the lattice's own LES
  choice; the DES family, which needs a RANS model and the LES together, runs Spalart-Allmaras and
  says so.

A ``turbulence`` chosen by hand always wins, and nothing here changes what a closure does. Pure, so
the rule is tested without a GPU or a project.
"""

from __future__ import annotations

from dataclasses import dataclass

from stokes.fast.lattice import SPALART_ALLMARAS

#: The solve's RANS models the preview does not model at all (addendum 4: Reynolds-stress models,
#: v2f and the low-Reynolds transition model); it runs Spalart-Allmaras and says that is not them.
REFUSED_RANS = frozenset({"LRR", "SSG", "v2f", "kkLOmega"})
#: The detached-eddy family (registered as LES): refused, the preview runs Spalart-Allmaras.
REFUSED_LES = frozenset(
    {
        "SpalartAllmarasDES",
        "SpalartAllmarasDDES",
        "SpalartAllmarasIDDES",
        "kOmegaSSTDES",
        "DeardorffDiffStress",
    }
)
#: The LES closures the lattice has under the solve's own names.
LES_CLOSURES = {"Smagorinsky": "smagorinsky", "WALE": "wale"}
SPALART_ALLMARAS_NAME = "SpalartAllmaras"
_SA_TEXT = "Spalart-Allmaras"


@dataclass(frozen=True)
class Following:
    """The result of following the solve's model."""

    solve_model: str
    """The solve's model as the model tree names it ("" when the project has no settings)."""
    closure: str | None
    """What to give the lattice as its closure: a key of ``stokes.fast.lattice.CLOSURES``, or None
    for the lattice's own choice by the cell Reynolds number."""
    same: bool
    """True when the preview's model is the solve's own (laminar to laminar, Smagorinsky to
    Smagorinsky, WALE to WALE, SpalartAllmaras to itself)."""
    refused: bool
    """True when the solve's model is one the preview does not model at all."""
    note: str
    """One line for the status and the panel; "" when there is nothing to say."""

    def to_json(self) -> dict[str, object]:
        return {
            "solve_model": self.solve_model,
            "closure": self.closure,
            "same": self.same,
            "refused": self.refused,
            "note": self.note,
        }


def follow(solve_model: str, family: str) -> Following:  # noqa: PLR0911  # one case, one answer
    """The mapping for a solve's turbulence model ``solve_model`` of family ``family`` (``laminar``,
    ``RAS`` or ``LES``, as ``stokes.engines.turbulence`` registers it). An empty or unknown model
    follows nothing: the lattice's own choice."""
    if not solve_model:
        return Following("", None, True, False, "")
    if family == "laminar":
        return Following(
            solve_model,
            None,
            True,
            False,
            "the solve is laminar; the preview runs a laminar lattice where its cells hold it",
        )
    if family == "RAS":
        if solve_model == SPALART_ALLMARAS_NAME:
            return Following(
                solve_model,
                SPALART_ALLMARAS,
                True,
                False,
                f"the solve uses {_SA_TEXT}; so does the preview",
            )
        if solve_model in REFUSED_RANS:
            return Following(
                solve_model,
                SPALART_ALLMARAS,
                False,
                True,
                f"the solve uses {solve_model}, which the preview does not model; it runs "
                f"{_SA_TEXT}, not the solve's model",
            )
        return Following(
            solve_model,
            SPALART_ALLMARAS,
            False,
            False,
            f"the solve uses {solve_model}; the preview runs {_SA_TEXT}",
        )
    if family == "LES":
        if solve_model in LES_CLOSURES:
            return Following(
                solve_model,
                LES_CLOSURES[solve_model],
                True,
                False,
                f"the solve uses LES {solve_model}; so does the preview",
            )
        if solve_model in REFUSED_LES:
            return Following(
                solve_model,
                SPALART_ALLMARAS,
                False,
                True,
                f"the solve uses {solve_model}, which the preview does not model; it runs "
                f"{_SA_TEXT}, not the solve's model",
            )
        return Following(
            solve_model,
            None,
            False,
            False,
            f"the solve uses LES {solve_model}; the preview runs its own LES closure",
        )
    return Following(solve_model, None, False, False, "")
