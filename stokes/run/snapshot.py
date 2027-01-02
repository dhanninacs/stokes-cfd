"""Turn the model into a `SolveSnapshot`: a pure description of the case to write (T-214a).

`build_solve_snapshot` reads the tree, the mesh result, the material and the tags, and returns
the same
frozen record `stokes.compile.of14.write` consumes. **It writes nothing and runs nothing**, so
the case
is a pure function of the model — which is what makes the writer testable and the run reproducible.

## Where the numbers come from, and why no default is acceptable

`nu = mu / rho`, both evaluated at the material's **reference temperature** through the API
the brief
names. A missing value is `solve.no_viscosity` rather than a plausible default: a solver run
on a made-up
viscosity converges to the wrong answer, and nothing downstream can tell.

## The patch list is the MESH's, not the boundaries'

Correction 2 is explicit and it matters: **iterate the patches the mesh actually has**
(`result.meta["patch_types"]`), and look each one's condition up. A boundary may exist for a
tag the mesh
never turned into a patch, and a patch may exist with no boundary at all — both are normal,
and both must
be expressed. The driver's own `unassigned` patch becomes the `unassigned` kind.

## The inlet direction, and a sign worth stating

For a `velocity_inlet` with `direction == "normal"`, the velocity is `magnitude x (-n)`, where
`n` is
`tag.anchor`'s area-weighted normal. **`n` points OUT of the part** (it follows the mesh's triangle
winding, which OCCT tessellates outward), and an inlet is inflow — so the sign flips. T-212's
duct engine
test asserts `sum(phi) = -3.0e-05 m³/s` at the inlet, which is what a correct inward velocity
produces;
a reversed normal would give `+3.0e-05` and fail.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import asdict, replace
from typing import TYPE_CHECKING, Any

from stokes.compile.snapshot import (
    ADJOINT_DEFAULTS,
    CONDITION_FIELDS,
    ENERGY_FIELDS,
    FLOW_FIELDS,
    KINDS,
    NON_ORTHO_LIMIT,
    ORTHO_LIMIT,
    PROFILE_FIELDS,
    THERMAL_FIELDS,
    TRANSIENT_CONTROL_DEFAULTS,
    TURBULENCE_FIELDS,
    TURBULENCE_MODES,
    TWO_D_PATCH_TYPES,
    PatchCondition,
    SolveSnapshot,
    SpeciesCase,
)
from stokes.cores import core_count
from stokes.engines.catalogue import ADJOINT_ENGINES, SPECIES_ENGINES, kinds_for
from stokes.engines.model import RELAXATION_PARAMS
from stokes.run.errors import SolveInvalid, SolvePartExcluded
from stokes.run.flow_conditions import (
    START_SHARE,
    FlowContext,
    Inflow,
    condition_values,
    inflow_of,
    initial_fields,
    mean_outlet_pressure,
    outlet_shares,
    reference_speed,
    with_automatic_start,
)
from stokes.run.profiles import apply_profiles, boundary_profiles, refuse_steady_only
from stokes.run.radiation import with_radiation
from stokes.run.species import patch_composition, species_case
from stokes.run.thermal import gravity_of, thermal_values
from stokes.run.two_phase import refuse_regions, with_two_fluids
from stokes.run.viscosity import viscosity_law

if TYPE_CHECKING:  # pragma: no cover - typing only
    from stokes.api.session import Session
    from stokes.model.nodes import Node

#: The kinds whose flow rate and mean pressure each run reports: every opening.
MONITORED_KINDS: tuple[str, ...] = (
    "velocity_inlet",
    "mass_flow_inlet",
    "volume_flow_inlet",
    "pressure_inlet",
    "pressure_outlet",
    "mass_flow_outlet",
)

# : The kind a `wall` boundary with `shear == "slip"` becomes. There is no `slip_wall`
# *condition kind*
#: in the catalogue, so this is where the two vocabularies meet.
_SLIP = "slip_wall"

# : The driver's default patch name (`stokes.mesh.drivers.blockmesh.DEFAULT_PATCH`). A patch
# with this
#: name is one no tag holds, so nothing fixes its value.
UNASSIGNED = "unassigned"


def build_solve_snapshot(
    session: Session, settings: Node, mesh_status: dict[str, Any]
) -> SolveSnapshot:
    """The case to write, from the model and a finished mesh.

    Raises `SolveInvalid` with a specific code for anything that cannot become a case: no
    mesh, a stale
    mesh, a failed mesh, no material, no viscosity, an unsupported kind.
    """
    require_mesh(mesh_status)
    project = session.require_project()
    merged = _with_patch_meta(project, mesh_status)
    if merged.get("preview"):
        raise SolveInvalid(
            "this mesh is a preview that stopped early: set Preview back to finished and generate "
            "it again",
            code="solve.mesh_preview",
        )
    refuse_regions(settings, merged)
    if len(merged.get("regions") or ()) > 1:
        from stokes.run.regions import build_multi_region

        snap = build_multi_region(session, settings, merged)
    else:
        snap = build_region_snapshot(session, settings, mesh_status)
        snap = with_two_fluids(session, settings, snap, merged)  # ADR-0059
    from stokes.run import zones
    from stokes.run.monitor_specs import build
    from stokes.run.phase_volume import with_phase_monitors

    snap = zones.attach(session, snap, merged)
    snap = with_automatic_start(snap, settings.params)
    return with_phase_monitors(build(session, settings, snap, merged))


def build_region_snapshot(
    session: Session,
    settings: Node,
    mesh_status: dict[str, Any],
    *,
    part_id: str = "",
    held: tuple[str, ...] | None = None,
    energy: bool | None = None,
    engine: str = "",
) -> SolveSnapshot:
    """One region's case: the whole case of a one-region mesh, or one fluid of several.

    ``part_id`` names the region's body and ``held`` the mesh patches it holds (None: all of
    them); ``energy`` and ``engine`` override the settings' for a region of a multi-region case
    (ADR-0042), which always solves energy with the `of14.fluid` writer.
    """
    project = session.require_project()
    # **The patches are on the RESULT NODE's meta, not in `status()`.** `status()` carries the
    # state,
    # the cell count and the quality — what a progress readout needs — while `patch_types` and
    # `patch_tags` are written by `MeshService._write_quality` into `node.meta`. Reading them from
    # `status` yielded an empty patch list, which is a case with no boundary conditions: a
    # silent wrong
    # answer rather than a refusal. Found by running the snapshot against a real meshed duct.
    mesh_status = _with_patch_meta(project, mesh_status)
    part_id = part_id or str(mesh_status.get("part") or "") or _domain_part(project)
    nu = _viscosity(session, project, part_id)
    params = dict(settings.params)
    if energy is not None:
        params["energy"] = energy
    if engine:
        params["engine"] = engine
    species_on = params.get("engine") in SPECIES_ENGINES
    if species_on:
        params["energy"] = True  # the species engine always solves energy (ADR-0052 decision 1)
    energy = bool(params.get("energy"))
    _require_flow_boundaries_meshed(project, mesh_status)
    _require_sound_cells(mesh_status)
    if held is not None:
        # Only this region's patches from here on: its conditions and its monitors.
        types = mesh_status.get("patch_types") or {}
        mesh_status = {
            **mesh_status,
            "patch_types": {name: types[name] for name in types if name in held},
        }
    refuse_steady_only(project, str(params.get("engine") or ""))
    energy_fields = _energy_fields(session, project, part_id, params) if energy else {}
    species = (
        species_case(session, params, float(energy_fields.get("T_ref", 300.0)))
        if species_on
        else None
    )
    basis = str(params.get("composition_basis") or "mass")
    rho = _rho(session, project, part_id, nu)
    flow = FlowContext(
        rho=rho,
        turbulence=str(params.get("turbulence") or "laminar") != "laminar",
        ideal_gas=energy and (species is not None or density_law(params) == "ideal_gas"),
        reference_temperature=float(energy_fields.get("T_ref", 300.0)),
    )
    inflows: list[Inflow] = []
    patches = _patches(
        session,
        project,
        mesh_status,
        energy=energy,
        turbulence=flow.turbulence,
        flow=flow,
        inflows=inflows,
        kinds=kinds_for(str(params.get("engine") or "")),
        transient=bool(params.get("transient", False)),
        # OpenFOAM's own solvers take the flow; the GPU and coupled ones read a velocity.
        exact_flow=str(params.get("engine") or "of14.").startswith("of14.")
        and params.get("engine") != "of14.adjoint",
        composition=None
        if species is None
        else lambda values, kind, patch: patch_composition(species, values, kind, patch, basis),
    )
    snap = SolveSnapshot(
        **energy_fields,
        # The mixture is an ideal gas whose molar mass is the starting mixture's (ADR-0052).
        density_model="ideal_gas" if species is not None else density_law(params),
        thermal_expansion=_thermal_expansion(session, project, part_id, energy_fields)
        if energy and species is None and density_law(params) == "boussinesq"
        else 0.0,
        molar_mass=_species_molar_mass(species)
        if species is not None
        else _number(params.get("molar_mass"))
        if params.get("molar_mass") is not None
        else 0.02897,
        species=species,
        transient=bool(params.get("transient", False)),
        delta_t=_number(params.get("delta_t")) if params.get("delta_t") is not None else 0.001,
        end_time=_number(params.get("end_time")) if params.get("end_time") is not None else 1.0,
        initial_velocity=_number(params.get("initial_velocity"))
        if params.get("initial_velocity") is not None
        else 1.0,
        initial_intensity=float(params.get("initial_intensity", 0.05)),
        initial_length_scale=_number(params.get("initial_length_scale"))
        if params.get("initial_length_scale") is not None
        else 0.01,
        initial_viscosity_ratio=float(params.get("initial_viscosity_ratio", 10.0)),
        **_transient_controls(params),
        settings_id=str(settings.id),
        cores=core_count(params.get("cores", 1)),
        non_orthogonal=_mesh_non_ortho(mesh_status) > NON_ORTHO_LIMIT,
        orthogonal=_mesh_orthogonal(mesh_status),
        tetrahedral=_mesh_tetrahedral(mesh_status),
        cells=_mesh_cells(mesh_status),
        engine="of14.incompressibleFluid"
        if params.get("engine") == "of14.kOmegaSST"
        else str(params.get("engine") or ""),
        turbulence=str(params.get("turbulence") or "laminar"),
        iterations=int(params.get("iterations") or 500),
        write_interval=int(params.get("write_interval") or 50),
        residual_target=float(params.get("residual_target") or 1e-3),
        relax_pressure=_factor(params, "relax_pressure"),
        relax_velocity=_factor(params, "relax_velocity"),
        relax_turbulence=_factor(params, "relax_turbulence"),
        relax_energy=_factor(params, "relax_energy"),
        # ADR-0051: the GPU choices; "cpu" (the default) is None, so a CPU run keeps its basis.
        pressure_solver=(
            str(params["pressure_solver"])
            if params.get("pressure_solver") in ("gpu", "gpu_amg")
            else None
        ),
        nu=nu,
        rho=rho,
        # None unless the viscosity follows the strain rate (ADR-0018 slice 5).
        viscosity_law=viscosity_law(material_of_part(project, part_id), rho),
        patches=patches,
        initial=initial_fields(
            params,
            patches,
            inflows,
            energy=energy,
            species=species is not None,
            region_temperature=_region_temperature(project, part_id),
        ),
        monitor_patches=tuple(
            name
            for name in _patch_names(mesh_status)
            if _kind_of(project, mesh_status, name) in MONITORED_KINDS
        ),
        **_adjoint_fields(params),
    )
    # A region of several is given its radiation with the others (`stokes.run.regions`).
    return with_radiation(project, params, snap) if held is None else snap


def _region_temperature(project: Any, part_id: str) -> float | None:
    """The region's own starting temperature, K, or None while it is automatic."""
    region = _material_of(project, part_id)
    value = None if region is None else region.params.get("start_temperature")
    return None if value is None else _number(value)


def _species_molar_mass(species: SpeciesCase) -> float:
    """The starting mixture's molar mass, kg/mol."""
    from stokes.physics.species.composition import mean_molar_mass

    masses = dict(zip(species.species, species.molar_masses, strict=True))
    return mean_molar_mass(species.initial, masses)


def _adjoint_fields(params: dict[str, Any]) -> dict[str, Any]:
    """The adjoint's objective and outlets (ADR-0041), read only for the adjoint engine so another
    engine's snapshot, and its basis, never carry them."""
    if params.get("engine") not in ADJOINT_ENGINES:
        return {}
    objective = str(params.get("adjoint_objective") or "pressure_loss")
    outlets = params.get("adjoint_outlets") or []
    return {
        "adjoint_objective": objective,
        "adjoint_outlets": tuple(str(name) for name in outlets)
        if objective == "flow_split"
        else (),
    }


def _factor(params: dict[str, Any], name: str) -> float | None:
    """A relaxation factor (ADR-0045): the stored number, or None for the engine's own."""
    value = params.get(name)
    return None if value is None else float(value)


def _energy_fields(
    session: Session, project: Any, part_id: str, params: dict[str, Any]
) -> dict[str, Any]:
    """The snapshot's energy fields (ADR-0027 step 2), asked only with the energy equation on.

    The material values come from `material.evaluate` at the material's reference temperature,
    the same rule as `nu`; a missing specific heat or conductivity is `solve.no_thermal_material`,
    the code `solve.check` already reports for it.
    """
    rho, mu = _evaluate(session, project, part_id)
    del rho
    material, cp, kappa = _thermal_properties(session, project, part_id)
    return {
        "energy": True,
        "mu": mu,
        "cp": cp,
        "kappa": kappa,
        "T_ref": _reference_temperature(session, material),
        "gravity": gravity_of(params.get("gravity")),
        "p_ref": _number(params.get("operating_pressure")) or 101325.0,
    }


#: The settings' density model (its enum, as the app shows it) to the snapshot's law name.
DENSITY_LAWS: dict[str, str] = {
    "constant": "constant",
    "perfectGas": "ideal_gas",
    "Boussinesq": "boussinesq",
}


def density_law(params: Any) -> str:  # Any: node params
    """The snapshot's density law for the settings' `density_model`.

    **Mapped, not passed through.** The settings enum says `perfectGas` (OpenFOAM's word, what
    the app shows) while the writer's law is `ideal_gas`; passing the enum through made every
    perfect-gas case set from the app fail to compile with "has no Foundation 14 fluid writer".
    A value the map does not know is passed through, so the writer refuses it by name.
    """
    named = str(params.get("density_model") or "constant")
    return DENSITY_LAWS.get(named, named)


def _thermal_expansion(
    session: Session, project: Any, part_id: str, energy_fields: dict[str, Any]
) -> float:
    """Boussinesq beta, 1/K: `-(d rho / d T) / rho` of the material's own density law at `T_ref`.

    **From the material, not a second number in the settings**, so the buoyancy follows the
    material the user chose: its Boussinesq method's beta, or 1/T for an ideal gas. A
    central difference over +-1 K is exact for both (linear in T, and 1/T to 1e-5). A density
    that does not change with temperature is refused: a Boussinesq case with beta = 0 would run
    with no buoyancy and say nothing.
    """
    region = _material_of(project, part_id)
    material = str(region.params.get("material")) if region is not None else ""
    t_ref = float(energy_fields.get("T_ref", 300.0))
    try:
        found = session.execute(
            "material.evaluate",
            material=material,
            properties=["density"],
            T=[t_ref - 1.0, t_ref, t_ref + 1.0],
        )
        entry = (found.get("properties") or {}).get("density") or {}
        low, mid, high = (float(v) for v in (entry.get("method") or entry.get("library") or []))
    except Exception as exc:
        raise SolveInvalid(
            f"the density of material {material!r} could not be evaluated for the Boussinesq "
            f"model: {exc}",
            code="solve.no_thermal_material",
            details={"material": material},
        ) from exc
    beta = -(high - low) / (2.0 * mid) if mid else 0.0
    if not beta > 0.0:
        raise SolveInvalid(
            f"material {material!r} has a density that does not fall with temperature, so the "
            "Boussinesq model would have no buoyancy; give it a Boussinesq or ideal-gas density",
            code="solve.no_thermal_material",
            details={"material": material, "thermal_expansion": beta},
        )
    return beta


def _thermal_properties(session: Session, project: Any, part_id: str) -> tuple[str, float, float]:
    """`(material id, cp, kappa)` of the domain's material at its reference temperature.

    Raises `SolveInvalid` (`solve.no_material` or `solve.no_thermal_material`) when either value
    cannot be had: the energy equation on a made-up conductivity is a wrong answer, not a run.
    """
    region = _material_of(project, part_id)
    if region is None:
        raise SolveInvalid(
            "the domain part's region has no material; give it one before solving",
            code="solve.no_material",
            details={"part": part_id},
        )
    material = str(region.params.get("material"))
    try:
        found = session.execute(
            "material.evaluate",
            material=material,
            properties=["specific_heat", "thermal_conductivity"],
            T=[_reference_temperature(session, material)],
        )
    except Exception as exc:
        raise SolveInvalid(
            f"the material of {region.path} could not be evaluated for energy: {exc}",
            code="solve.no_thermal_material",
            details={"material": material},
        ) from exc
    cp, kappa = _scalar(found, "specific_heat"), _scalar(found, "thermal_conductivity")
    if not cp or not kappa:
        raise SolveInvalid(
            f"the material of {region.path} needs a specific heat and a thermal conductivity "
            "for the energy equation",
            code="solve.no_thermal_material",
            details={"material": material},
        )
    return material, cp, kappa


def _with_patch_meta(project: Any, mesh_status: dict[str, Any]) -> dict[str, Any]:
    """`mesh_status` with the result node's `patch_types` and `patch_tags` merged in.

    A copy, so the caller's dict is untouched — and `status()` values win where both have a
    key, because
    `status` is the fresher view of state that changes (`stale`, `ok`).
    """
    if mesh_status.get("patch_types") is not None:
        return mesh_status
    result_id = str(mesh_status.get("result") or "")
    node = project.find(result_id) if result_id else None
    if node is None:
        return mesh_status
    merged = dict(node.meta)
    merged.update(mesh_status)
    merged["patch_types"] = dict(node.meta.get("patch_types") or {})
    merged["patch_tags"] = dict(node.meta.get("patch_tags") or {})
    return merged


def require_mesh(mesh_status: dict[str, Any]) -> None:
    """Refuse a mesh that cannot be solved, naming which of the three cases it is."""
    state = str(mesh_status.get("state") or "")
    if not mesh_status.get("result"):
        raise SolveInvalid("there is no mesh result; run Mesh first", code="solve.no_mesh")
    if state == "failed":
        raise SolveInvalid(
            "the mesh failed; fix it before solving",
            code="solve.mesh_failed",
            details={"mesh": mesh_status.get("result")},
        )
    if state != "done":
        raise SolveInvalid(
            f"the mesh is {state!r}; a solve needs a finished mesh",
            code="solve.no_mesh",
            details={"state": state},
        )
    if mesh_status.get("stale"):
        raise SolveInvalid(
            "the mesh is stale: its settings changed since it was made",
            code="solve.mesh_stale",
            details={"mesh": mesh_status.get("result")},
        )


def _domain_part(project: Any) -> str:
    """The part a region's tag holds, when the caller did not name one.

    **Read from the regions**, which is where the domain part actually is: a `region` reaches bodies
    through its tag (ADR-0022 decision 4.1). `status()` has no `part` key, so a snapshot that
    insisted
    on one built a case with no `nu` — a silent failure rather than a refusal.
    """
    for node in project.root.walk():
        if getattr(node, "type", "") != "region":
            continue
        tag = project.find(str(node.params.get("tag") or ""))
        if tag is None:
            continue
        for member in _members(tag):
            found = str(member.get("part") or "")
            if found:
                # **A body left out of the simulation cannot be the domain part** (T-221, the
                # mesher's rule at the next layer). Refused rather than skipped: skipping builds
                # the case from whichever body came second, which is a case nobody asked for.
                node_part = project.find(found)
                if node_part is not None and node_part.params.get("simulate", True) is False:
                    raise SolvePartExcluded(
                        f"{node_part.name!r} is left out of the simulation, so it cannot be the "
                        "part the case is built from: use it in the simulation again, or mesh a "
                        "different body"
                    )
                return found
    return ""


def _members(tag: Any) -> list[Any]:
    """A tag's members as a list, whether stored as JSON text or already parsed."""
    raw = tag.params.get("members")
    if isinstance(raw, str):
        import json

        try:
            raw = json.loads(raw) if raw.strip() else []
        except ValueError:
            return []
    return list(raw or [])


def _material_of(project: Any, part_id: str) -> Any:
    """The region whose tag holds the domain part, and its material.

    A region reaches bodies only through its tag (ADR-0022 decision 4.1), so the part is found
    by asking
    which region's tag names it.
    """
    for node in project.root.walk():
        if getattr(node, "type", "") != "region":
            continue
        tag_ref = str(node.params.get("tag") or "")
        if not tag_ref:
            continue
        tag = project.find(tag_ref)
        if tag is None:
            continue
        if _tag_holds(project, tag, part_id) and str(node.params.get("material") or ""):
            return node
    return None


def material_of_part(project: Any, part_id: str) -> Any:
    """The material node of the region that holds the domain part, or None."""
    region = _material_of(project, part_id)
    return None if region is None else project.find(str(region.params.get("material")))


def _tag_holds(project: Any, tag: Any, part_id: str) -> bool:
    """Whether a tag's members name a part.

    **The stored form is a JSON STRING, not a list** — `tag.params["members"]` holds serialised JSON
    (the tag commands write it that way), so `.get` on it raised `AttributeError: 'str' object
    has no
    attribute 'get'`. Found by running the snapshot against a real meshed duct; a unit test with a
    hand-built node would have hidden it by using a list.
    """
    del project
    return any(
        isinstance(member, dict) and str(member.get("part") or "") == part_id
        for member in _members(tag)
    )


def _evaluate(session: Session, project: Any, part_id: str) -> tuple[float, float]:
    """`(rho, mu)` of the domain part's material at its reference temperature, in SI."""
    region = _material_of(project, part_id)
    if region is None:
        raise SolveInvalid(
            "the domain part's region has no material; give it one before solving",
            code="solve.no_material",
            details={"part": part_id},
        )
    material = str(region.params.get("material"))
    # **`material.evaluate` is a command**, so it is called through the session — the same path a
    # client uses, which means the snapshot cannot read a material the command would refuse.
    try:
        # **At the material's own reference temperature.** The command fills a grid otherwise,
        # and its
        # endpoints are `T_min`/`T_max` — `nu = mu/rho` is defined at the reference state, so
        # asking for
        # one temperature is what makes the snapshot reproducible.
        found = session.execute(
            "material.evaluate",
            material=material,
            properties=["density", "viscosity"],
            T=[_reference_temperature(session, material)],
        )
    except Exception as exc:
        raise SolveInvalid(
            f"the material of {region.path} could not be evaluated: {exc}",
            code="solve.no_viscosity",
            details={"material": material},
        ) from exc
    rho, mu = _scalar(found, "density"), _scalar(found, "viscosity")
    if not rho or not mu:
        raise SolveInvalid(
            f"the material of {region.path} has no density and viscosity at its reference "
            "temperature",
            code="solve.no_viscosity",
            details={"material": material},
        )
    return float(rho), float(mu)


def _viscosity(session: Session, project: Any, part_id: str) -> float:
    """`nu = mu / rho`, in m²/s."""
    rho, mu = _evaluate(session, project, part_id)
    if rho <= 0.0:
        raise SolveInvalid(
            f"the material's density is {rho}; a kinematic viscosity needs a positive one",
            code="solve.no_viscosity",
            details={"rho": rho},
        )
    return mu / rho


def material_problem(session: Session) -> SolveInvalid | None:
    """Why the domain's material cannot give a viscosity, or `None` when it can.

    **`solve.check` asks this too**, so a set-up the snapshot would refuse is reported as not ready
    before Run is pressed. The rules are the snapshot's own `_viscosity` rules, not a copy of them.
    """
    project = session.require_project()
    try:
        _viscosity(session, project, _domain_part(project))
    except SolveInvalid as exc:
        return exc
    return None


def thermal_problem(session: Session) -> SolveInvalid | None:
    """Why the domain's material cannot give a specific heat and a conductivity, or `None`.

    **Asked only when the energy equation is on** (ADR-0027 decision 3): the flow alone never reads
    these, so a material without them is fine until the temperature is solved. The rule is the
    catalogue's, through `material.evaluate`, the same path `material_problem` takes.
    """
    project = session.require_project()
    try:
        part_id = _domain_part(project)
        region = _material_of(project, part_id)
    except SolveInvalid:
        return None  # `material_problem` reports a missing region or material
    if region is None:
        return None
    try:
        _thermal_properties(session, project, part_id)
    except SolveInvalid as exc:
        return exc
    return None


def _rho(session: Session, project: Any, part_id: str, nu: float) -> float:
    """The density, for the snapshot's `rho` — the writer only needs it for the pressure scale."""
    del nu
    rho, _ = _evaluate(session, project, part_id)
    return rho


def _patch_names(mesh_status: dict[str, Any]) -> tuple[str, ...]:
    """The patch names the mesh has, in the driver's order."""
    kinds = mesh_status.get("patch_types") or {}
    return tuple(str(name) for name in kinds)


def _mesh_non_ortho(mesh_status: dict[str, Any]) -> float:
    """The built mesh's max non-orthogonality in degrees, as checkMesh measured it; 0 unknown."""
    quality = mesh_status.get("quality")
    value = quality.get("max_non_ortho") if isinstance(quality, dict) else None
    try:
        return float(value) if value is not None else 0.0
    except (TypeError, ValueError):
        return 0.0


def _mesh_orthogonal(mesh_status: dict[str, Any]) -> bool:
    """Whether checkMesh measured the built mesh's max non-orthogonality below `ORTHO_LIMIT`.
    Unknown is not orthogonal: `_mesh_non_ortho` reads an unmeasured mesh as 0."""
    quality = mesh_status.get("quality")
    value = quality.get("max_non_ortho") if isinstance(quality, dict) else None
    try:
        return value is not None and 0.0 <= float(value) < ORTHO_LIMIT
    except (TypeError, ValueError):
        return False


def _mesh_tetrahedral(mesh_status: dict[str, Any]) -> bool:
    """Whether a tenth of the built mesh's cells or more are tetrahedra, by its check."""
    quality = mesh_status.get("quality")
    counts = quality.get("cell_types") if isinstance(quality, dict) else None
    if not isinstance(counts, dict):
        return False
    numbers = {k: v for k, v in counts.items() if isinstance(v, int) and not isinstance(v, bool)}
    return 10 * numbers.get("tet", 0) >= max(sum(numbers.values()), 1)


def _mesh_cells(mesh_status: dict[str, Any]) -> int:
    """The built mesh's cell count from `mesh.status`, or its quality block; 0 unknown."""
    quality = mesh_status.get("quality")
    for value in (
        mesh_status.get("cells"),
        quality.get("cells") if isinstance(quality, dict) else None,
    ):
        try:
            count = int(value or 0)
        except (TypeError, ValueError):
            continue
        if count > 0:
            return count
    return 0


#: The kinds that carry the flow in or out: a run without one of them solves another problem.
FLOW_KINDS = frozenset(
    {
        "velocity_inlet",
        "mass_flow_inlet",
        "volume_flow_inlet",
        "pressure_inlet",
        "pressure_outlet",
        "mass_flow_outlet",
    }
)


def _require_sound_cells(mesh_status: dict[str, Any]) -> None:
    """Refuse a solve on a mesh with cells of negative volume.

    **Measured on the gyroid exchanger (2026-11-20):** cfMesh's polyhedral mesh with layers had 12
    cells of negative volume (aspect ratio 1.8e139); the quality said "not met" and the solve ran
    anyway. A negative volume is not a poor cell but a wrong one: no setting of the solver makes its
    answer mean anything. Other failed checks (skewness, non-orthogonality, unused points, a mesh in
    pieces) stay warnings on the Mesh card, because the answer can still be right.
    """
    quality = mesh_status.get("quality") or {}
    negative = quality.get("negative_volume_cells")
    if isinstance(negative, int) and negative > 0:
        raise SolveInvalid(
            f"the mesh has {negative} cell{'' if negative == 1 else 's'} of negative volume, "
            "which no solver can use: generate the mesh again with smaller cells, fewer or "
            "thinner wall layers, or another mesher",
            code="solve.negative_cells",
            details={"negative_volume_cells": negative},
        )


def _require_flow_boundaries_meshed(project: Any, mesh_status: dict[str, Any]) -> None:
    """Refuse a solve when an inlet or outlet boundary has no patch in the mesh.

    **Measured on the mixing elbow (2026-11-08):** cfMesh's Cartesian mesh at 5 mm cells lost the
    25 mm hot inlet altogether - its faces became wall - and checkMesh still said the quality was
    ok. The run then solved a single cold stream and reported 293.4 K at the outlet where the
    energy balance gives 296.3 K: a wrong answer with nothing on screen to say so. A missing wall
    or symmetry plane only changes which wall the faces belong to; a missing inflow or outflow
    changes the problem, so only those refuse.
    """
    # **A patch can be there with no faces**: cfMesh kept `hot_inlet` in the boundary file with
    # `nFaces 0`. The result's `mesh_patch` nodes carry the face counts (an empty patch has none),
    # so when the result has them, only a patch with faces counts.
    result = (
        project.find(str(mesh_status.get("result") or "")) if mesh_status.get("result") else None
    )
    surfaces = [c for c in getattr(result, "children", None) or [] if c.type == "mesh_patch"]
    faced = {c.name for c in surfaces if int(c.params.get("faces") or 0) > 0} if surfaces else None
    meshed = {
        node.id
        for patch in _patch_names(mesh_status)
        if (faced is None or patch in faced)
        and (node := _boundary_for(project, mesh_status, patch)) is not None
    }
    missing = sorted(
        node.name
        for node in project.root.walk()
        if getattr(node, "type", "") == "boundary"
        and str(node.params.get("kind") or "") in FLOW_KINDS
        and node.id not in meshed
    )
    if missing:
        names = ", ".join(missing)
        raise SolveInvalid(
            f"the mesh has no faces for {names}: the mesher lost "
            f"{'it' if len(missing) == 1 else 'them'}. Make the cells smaller than "
            f"{'its' if len(missing) == 1 else 'their'} width (Mesh: How fine) or use "
            "snappyHexMesh, then generate again",
            code="solve.boundary_not_meshed",
            details={"boundaries": missing},
        )


def _boundary_for(project: Any, mesh_status: dict[str, Any], patch: str) -> Any:
    """The boundary node whose tag the mesh put on this patch, or None.

    **The join is patch → tag → boundary, and it is the reverse of the obvious one.**
    `meta.patch_tags`
    maps the DRIVER's patch names (`xmin`, `xmax`, `walls`) to tag ids, so the tag names the
    patch, not
    the other way round — and a tag the driver never mapped appears in no patch at all.

    Comparing a patch NAME to a tag ID (the first version) therefore found nothing and marked every
    patch `unassigned`, which is a mesh with no boundary conditions rather than an error. Found by
    running the snapshot against a real meshed duct.
    """
    if patch == UNASSIGNED:
        return None
    tag_id = _tag_for(project, patch)
    if not tag_id:
        return None
    for node, param in project.referrers(tag_id):
        if getattr(node, "type", "") == "boundary" and param == "tag":
            return node
    return None


def _tag_for(project: Any, patch: str) -> str:
    """The tag id a patch's faces came from, read from the tree.

    **`patch_tags` and `patch_types` do not share a key vocabulary** — the trap here.
    `mesh_result.meta`
    holds `patch_types` keyed by PATCH name (`inlet`, `outlet`, `walls`) and `patch_tags`
    keyed by SIDE
    name (`xmin`, `xmax`, `ymin`, …), because `blockMesh` names its boundary faces after the
    box's six
    sides and the tag mapping is what renames them. A patch name looked up in `patch_tags` therefore
    always missed, every patch came out `unassigned`, and the case had no boundary conditions
    at all —
    a silent wrong answer rather than an error.

    **The join is the tag's name.** `MeshSnapshot.sides` maps a side to "the NAME of
    the tag
    whose faces lie on it — that name becomes the patch's name", so a patch named `inlet`
    comes from the
    tag named `inlet`, and the boundary node of that tag is what carries the condition.
    Matching by name
    needs no new field on the result and no assumption about the driver's side ordering.

    **The boundary's own name is only the second choice.** It used to be the only one, which holds
    while a boundary is called what its tag is called. `inlet` given to the tag `opening_1` of an
    extracted fluid was then refused as a boundary "the mesher lost" (2026-12-22). It is still
    tried, for a tag renamed since the mesh was made.
    """
    by_name = ""
    for node in project.root.walk():
        if getattr(node, "type", "") != "boundary":
            continue
        tag_id = str(node.params.get("tag") or "")
        tag = project.find(tag_id) if tag_id else None
        if tag is not None and str(tag.name) == patch:
            return tag_id
        if str(node.name) == patch:
            by_name = tag_id
    return by_name


def _kind_of(project: Any, mesh_status: dict[str, Any], patch: str) -> str:
    """The condition kind for a patch: its boundary's kind, or `unassigned`."""
    node = _boundary_for(project, mesh_status, patch)
    if node is None:
        return UNASSIGNED
    kind = str(node.params.get("kind") or UNASSIGNED)
    # **A `wall` with `shear: slip` is a `slip_wall`**, the one place two vocabularies meet:
    # the boundary
    # model has no slip kind of its own, and the writer has no shear parameter.
    if kind == "wall" and str(node.params.get("shear") or "") == "slip":
        return _SLIP
    return kind


def _patches(
    session: Session,
    project: Any,
    mesh_status: dict[str, Any],
    *,
    energy: bool = False,
    turbulence: bool = False,
    kinds: tuple[str, ...] = KINDS,
    transient: bool = False,
    composition: Callable[[dict[str, Any] | None, str, str], Any] | None = None,
    exact_flow: bool = True,
    flow: FlowContext | None = None,
    inflows: list[Inflow] | None = None,
) -> tuple[PatchCondition, ...]:
    """One `PatchCondition` per patch the MESH has, in the mesh's order.

    **The mesh's patches, not the boundaries'** (correction 2): a boundary for a tag the mesh
    never made
    into a patch would name a patch the case does not have, and a patch with no boundary must
    still be
    written or the solver refuses the case with a FOAM FATAL about a missing field entry.

    With ``energy`` on, each patch also carries its temperature condition (`stokes.run.thermal`);
    off, the thermal fields keep their `None` defaults. ``exact_flow`` off leaves a
    volumetric-flow inlet as its mean speed only, for a solver that cannot read a flow rate.

    ``flow`` is the region's density and flow model (a unit density, laminar, without one) and
    ``inflows`` a list this fills with each inlet's flow, for the starting fields.
    """
    flow = flow or FlowContext(rho=1.0, turbulence=turbulence)
    fractions: dict[str, float] = {}
    types = mesh_status.get("patch_types") or {}
    out: list[PatchCondition] = []
    for patch in _patch_names(mesh_status):
        patch_type = str(types.get(patch) or "patch")
        # **A 2D front/back patch is the mesher's, never the user's** (ADR-0031 decision 6): its
        # kind is its mesh type whatever boundary names it, so it cannot be reassigned.
        kind = (
            patch_type if patch_type in TWO_D_PATCH_TYPES else _kind_of(project, mesh_status, patch)
        )
        values = _values(session, project, mesh_status, patch, kind)
        own = _boundary_for(project, mesh_status, patch)
        if own is not None:
            values.update(condition_values(own.params, kind, patch, turbulence=flow.turbulence))
        if "flow_fraction" in values:
            fractions[patch] = values.pop("flow_fraction")
        if kind == "volume_flow_inlet" and not exact_flow:
            values.pop("volume_flow", None)
        if kind == "volume_flow_inlet":
            # Written as the velocity inlet of the same mean speed, so turbulence, the GPU engines
            # and every later check see a speed; `volume_flow` keeps the exact flow for the writers
            # that can give the solver the flow itself (`boundaries._inlet_velocity`).
            kind = "velocity_inlet"
        if kind not in kinds:
            raise SolveInvalid(
                f"the patch {patch!r} has condition {kind!r}, which this writer cannot express",
                code="solve.unsupported_kind",
                details={"patch": patch, "kind": kind},
            )
        if energy:
            node = _boundary_for(project, mesh_status, patch)
            values.update(thermal_values(None if node is None else node.params, kind, patch))
            if kind in ("pressure_outlet", "pressure_inlet") and node is not None:
                # The `fluid` writer needs the outlet's height for `p_rgh` (ADR-0027 step 5).
                centroid = _anchor(session, str(node.params.get("tag") or "")).get("centroid")
                if centroid is not None and len(centroid) == 3:
                    values["centroid"] = (
                        float(centroid[0]),
                        float(centroid[1]),
                        float(centroid[2]),
                    )
        if composition is not None:
            # The species engine's inflow and backflow mixtures (ADR-0052 decision 6).
            node = _boundary_for(project, mesh_status, patch)
            mixture = composition(None if node is None else dict(node.params), kind, patch)
            if mixture is not None:
                values["composition"] = mixture
        if turbulence and kind in (
            "velocity_inlet",
            "mass_flow_inlet",
            "pressure_inlet",
            "pressure_outlet",
        ):
            # The inflow group (ADR-0028). Only with kOmegaSST, so a laminar basis is unchanged.
            values.update(_turbulence_values(_boundary_for(project, mesh_status, patch)))
        if kind in ("velocity_inlet", "mass_flow_inlet", "pressure_outlet"):
            # Values that vary in time (ADR-0022 addendum 2026-11-24): the mean as the constant,
            # and the profile itself on a transient run.
            node = _boundary_for(project, mesh_status, patch)
            if node is not None:
                apply_profiles(session, project, node, values, transient=transient)
            if not exact_flow:
                values.pop("volume_flow", None)
                values.pop("volume_flow_profile", None)
        out.append(PatchCondition(patch, patch_type, kind, **values))
    return _with_flows(session, project, mesh_status, out, fractions, flow, inflows)


def _with_flows(
    session: Session,
    project: Any,
    mesh_status: dict[str, Any],
    patches: list[PatchCondition],
    fractions: dict[str, float],
    flow: FlowContext,
    inflows: list[Inflow] | None,
) -> tuple[PatchCondition, ...]:
    """The patches with what depends on the region's other openings (`stokes.run.flow_conditions`):
    the mass flow of an outlet given as a fraction, and the turbulence's speed of an inlet whose
    velocity is not given. Fills ``inflows``."""
    found: dict[str, tuple[Inflow | None, float, float]] = {}
    for condition in patches:
        if condition.kind not in ("velocity_inlet", "mass_flow_inlet", "pressure_inlet"):
            continue
        node = _boundary_for(project, mesh_status, condition.name)
        if node is None:
            continue
        area = float(_anchor(session, str(node.params.get("tag") or "")).get("area") or 0.0)
        rho = flow.inlet_density(node.params)
        inward = _along_normal(session, node, 1.0)
        found[condition.name] = (inflow_of(condition, inward, area, rho), area, rho)
    known = [inflow for inflow, _area, _rho in found.values() if inflow is not None]
    if inflows is not None:
        inflows.extend(known)
    shares = outlet_shares(fractions, patches, known)
    outlet = mean_outlet_pressure(patches)
    out: list[PatchCondition] = []
    for condition in patches:
        changes: dict[str, Any] = {}
        if condition.name in shares:
            changes["mass_flow"] = shares[condition.name]
        pressure = condition.kind == "pressure_inlet"
        if condition.name in found and (flow.turbulence or pressure):
            inflow, area, rho = found[condition.name]
            speed = reference_speed(condition, inflow, area, rho, outlet)
            if speed is not None:
                changes["reference_speed"] = speed
            if speed is not None and pressure:
                node = _boundary_for(project, mesh_status, condition.name)
                changes["velocity"] = _along_normal(session, node, START_SHARE * speed)
        out.append(replace(condition, **changes) if changes else condition)
    return tuple(out)


def _values(  # noqa: PLR0911 - one return per condition kind
    session: Session, project: Any, mesh_status: dict[str, Any], patch: str, kind: str
) -> dict[str, Any]:
    """The condition's values for a patch, in the snapshot's vocabulary."""
    node = _boundary_for(project, mesh_status, patch)
    if node is None:
        return {}
    params = node.params
    if kind == "velocity_inlet":
        direction = str(params.get("direction") or "normal")
        values: dict[str, Any] = {}
        if direction == "components":
            velocity = (
                _number(params.get("velocity_x")),
                _number(params.get("velocity_y")),
                _number(params.get("velocity_z")),
            )
        elif direction == "vector":
            unit = _unit(params.get("direction_vector"))
            speed = _number(params.get("velocity"))
            velocity = (unit[0] * speed, unit[1] * speed, unit[2] * speed)
        else:
            speed = _number(params.get("velocity"))
            velocity = _along_normal(session, node, speed)
            flatness = _anchor(session, str(params.get("tag") or "")).get("flatness", 1.0)
            if speed != 0.0 and float(flatness) < FLAT_INLET:
                # One vector for faces that face several ways blows in through one slot and out
                # through the opposite one (four tangential swirl slots, 2026-12-06: the outflowing
                # slot held its cells at the thermo table's 3500 K ceiling).
                values["normal_speed"] = speed
        return {"velocity": velocity, **values}
    if kind == "mass_flow_inlet":
        return {"mass_flow": _number(params.get("mass_flow"))}
    if kind == "volume_flow_inlet":
        return _volume_flow_values(session, node, patch)
    if kind in ("device_intake", "device_exhaust"):
        return _device_values(project, node, kind)
    if kind == "pressure_outlet":
        return {"pressure": _number(params.get("pressure"))}
    if kind == "pressure_inlet":
        return {"total_pressure": _number(params.get("total_pressure"))}
    if kind == "mass_flow_outlet":
        if str(params.get("outlet_flow") or "mass_flow") == "fraction":
            return {"flow_fraction": _number(params.get("flow_fraction"))}
        return {"mass_flow": _number(params.get("mass_flow"))}
    if kind == "wall" and str(params.get("shear") or "") == "slip":
        return {}
    return {}


def mean_speed(session: Session, node: Any, patch: str) -> float:  # Any: the boundary Node
    """The speed of a volumetric-flow inlet: its flow over the area of its faces (`tag.anchor`).

    A tag with no area yet (its part is not meshed for display) has no speed, and an inlet of zero
    speed is a run that does nothing, so it is refused by name."""
    flow = _number(node.params.get("volume_flow"))
    varying = boundary_profiles(session.require_project(), node).get("volume_flow")
    if varying is not None:
        flow = varying.time_mean()
    area = float(_anchor(session, str(node.params.get("tag") or "")).get("area") or 0.0)
    if flow <= 0.0 or area <= 0.0:
        what = "a volumetric flow above zero" if flow <= 0.0 else "faces with an area"
        raise SolveInvalid(
            f"the volumetric-flow inlet {patch!r} needs {what}",
            code="solve.invalid",
            details={"patch": patch, "volume_flow": flow, "area": area},
        )
    return flow / area


def _volume_flow_values(session: Session, node: Any, patch: str) -> dict[str, Any]:
    """The velocity inlet a volumetric flow amounts to, and the flow itself."""
    speed = mean_speed(session, node, patch)
    values: dict[str, Any] = {
        "velocity": _along_normal(session, node, speed),
        "volume_flow": _number(node.params.get("volume_flow")),
    }
    flatness = _anchor(session, str(node.params.get("tag") or "")).get("flatness", 1.0)
    if float(flatness) < FLAT_INLET:
        values["normal_speed"] = speed
    return values


def _device_values(project: Any, node: Any, kind: str) -> dict[str, Any]:
    """A device half's airflow, its partner's patch and (the exhaust) its heat.

    **The exhaust holds the numbers** and the intake reads them through its partner, so the two
    halves cannot disagree about the airflow. The patch of a boundary is named after its tag
    (`_tag_for`). A partner that is missing or of the wrong kind leaves the values out and the
    writer refuses the patch by name; `setup.check` has already said why (`setup.partner_missing`).
    """
    partner_id = node.params.get("partner")
    partner = project.find(partner_id) if isinstance(partner_id, str) and partner_id else None
    if partner is None or getattr(partner, "type", "") != "boundary":
        return {}
    exhaust = node if kind == "device_exhaust" else partner
    tag = project.find(str(partner.params.get("tag") or ""))
    values: dict[str, Any] = {
        "partner_patch": str(partner.name if tag is None else tag.name),
        "volume_flow": _number(exhaust.params.get("volume_flow")),
    }
    if kind == "device_exhaust":
        values["heat"] = _number(node.params.get("heat"))
    return values


def _turbulence_values(node: Any) -> dict[str, Any]:
    """The inflow turbulence group of a boundary, as the snapshot carries it (ADR-0028).

    A mode the model does not offer yields nothing, and the writer then refuses the patch with
    `compile.invalid`, rather than inventing a group for it.
    """
    if node is None:
        return {}
    params = node.params
    mode = str(params.get("turbulence") or "")
    if mode not in TURBULENCE_MODES:
        return {}
    values: dict[str, Any] = {
        "turbulence_mode": mode,
        "intensity": _number(params.get("intensity")),
    }
    if mode == "intensity_ratio":
        values["viscosity_ratio"] = _number(params.get("viscosity_ratio"))
    else:
        values["length_scale"] = _number(params.get("length_scale"))
    return values


#: Below this `tag.anchor` flatness (|sum of area x normal| / area) a `normal` inlet is written
#: face by face (`surfaceNormalFixedValue`). A flat face with a 2 % rim sliver at 90 degrees reads
#: 0.98; four opposed slots near 0, a half cylinder 0.64.
FLAT_INLET = 0.9


def _along_normal(session: Session, boundary: Any, speed: float) -> tuple[float, float, float]:
    """`speed x (-n)`, where `n` is the tag's outward normal.

    **The sign is the whole point**: `tag.anchor`'s normal points out of the part, and an inlet is
    inflow, so the velocity is opposite it. A tag whose anchor cannot be found falls back to
    the axis
    the boundary's own direction names, which keeps a half-set-up project checkable rather
    than crashing.
    """
    if speed == 0.0:
        return (0.0, 0.0, 0.0)
    tag_id = str(boundary.params.get("tag") or "")
    found = _anchor(session, tag_id)
    normal = tuple(float(v) for v in (found.get("normal") or (0.0, 0.0, 0.0)))
    length = sum(v * v for v in normal) ** 0.5
    if length < 1e-12:
        return (0.0, 0.0, 0.0)
    return (-speed * normal[0] / length, -speed * normal[1] / length, -speed * normal[2] / length)


def _anchor(session: Session, tag_id: str) -> dict[str, Any]:
    """`tag.anchor`'s entry for one tag: `{centroid, normal, area}`, the normal pointing OUT
    of the part.

    **Through the command**, so the snapshot and the viewport agree about a tag's normal — and a tag
    whose anchor cannot be computed yields no normal, which `_along_normal` treats as a zero
    velocity
    rather than crashing a set-up that `solve.check` will report.
    """
    if not tag_id:
        return {}
    try:
        found = session.execute("tag.anchor", tags=[tag_id])
    except Exception:
        return {}
    anchors = found.get("anchors") or []
    if len(anchors) == 1:
        # One tag was asked for, so one anchor comes back — and matching on the id would FAIL,
        # because
        # `tag.anchor` puts the tag's PATH in `tag` (`"/geometry/tags/inlet"`), not its id.
        # Comparing
        # the two always missed, the normal came back zero, and an inlet got a zero velocity: a case
        # that runs and does nothing, rather than an error. Found by running it.
        return dict(anchors[0])
    for item in anchors:
        if str(item.get("tag") or "") in (tag_id, _path_of(session, tag_id)):
            return dict(item)
    return {}


def _path_of(session: Session, node_id: str) -> str:
    """A node's path, or "" — the form `tag.anchor` reports a tag as."""
    node = session.require_project().find(node_id) if node_id else None
    return str(getattr(node, "path", "") or "")


def _unit(vector: Any) -> tuple[float, float, float]:
    """A direction as a unit vector. A zero vector has no direction, and the model refuses one."""
    values = tuple(_number(v) for v in (vector or (0.0, 0.0, 0.0)))
    length = sum(v * v for v in values) ** 0.5
    if length < 1e-12:
        raise SolveInvalid(
            "a direction vector cannot be zero-length",
            code="solve.invalid",
            details={"direction_vector": list(values)},
        )
    return (values[0] / length, values[1] / length, values[2] / length)


def _reference_temperature(session: Session, material: str) -> float:
    """The material's `T_ref` in kelvin, read from its NODE.

    **Not from `material.list`**, which returns a plain list of summaries carrying no `T_ref`
    — reading
    it as a dict raised `'list' object has no attribute 'get'`, found by running the snapshot
    against a
    real project. `T_ref` is a `QuantityValue` on the material node. 300 K when the node or
    the value
    cannot be read, which is the catalogue's own default for a gas.
    """
    node = session.require_project().find(material)
    if node is None:
        return 300.0
    return _number(node.params.get("T_ref")) or 300.0


def _scalar(reply: dict[str, Any], name: str) -> float:
    """One property's first value from `material.evaluate`'s reply.

    The shape is `{"properties": {name: {"method": [values], "unit": …}}}`, and the grid has
    one entry
    because the call asked for one temperature. **A property the reply marks `missing` is
    0.0**, which
    the caller turns into `solve.no_viscosity` rather than writing a case with no viscosity.
    """
    entry = (reply.get("properties") or {}).get(name) or {}
    if entry.get("missing"):
        return 0.0
    values = entry.get("method") or entry.get("library") or []
    return float(values[0]) if values else 0.0


def _number(value: Any) -> float:
    """A parameter's value as a float, unwrapping a `QuantityValue`."""
    return float(getattr(value, "value", value) or 0.0)


def _transient_controls(params: Any) -> dict[str, Any]:  # Any: node params
    """The adaptive step, the write time and the averaging, read only for a transient run.

    A steady run carries the "off" values whatever the settings hold, so an Adaptive time step left
    on from an earlier transient run neither writes anything nor moves a steady run's basis.
    """
    if not params.get("transient", False):
        return {}
    adaptive = bool(params.get("adjustable_time_step", False))
    average = bool(params.get("time_average", False))
    return {
        "max_courant": float(params.get("max_courant") or 1.0) if adaptive else 0.0,
        "write_time": _number(params.get("write_time"))
        if params.get("write_time") is not None
        else 0.0,
        "average": average,
        "average_start": _number(params.get("average_start"))
        if average and params.get("average_start") is not None
        else 0.0,
    }


def solve_basis(snap: SolveSnapshot, mesh_basis: str, mesh_job: str, engine_string: str) -> str:
    """The sha1 of everything that decides what the case is.

    **`host` is deliberately out**, for the reason `mesh_basis` excludes it: the same inputs on
    another machine produce the same case, and a basis that moves for no reason is one users learn
    to ignore.

    **A parallel case is a different case.** Above one rank the writer adds
    `system/decomposeParDict` and the run is decomposed, so the rank count is in the basis;
    without it, raising the count would hand back the old serial run as "already solved". One
    rank keeps the historical body, so a serial basis is unchanged.

    **The adjoint's objective and outlets are in only away from their defaults** (ADR-0041), so a
    pressure-loss adjoint run keeps the basis it had before the flow split's adjoint existed.

    **The energy fields are in only when energy is on** (ADR-0027 step 2), for the same reason: a
    flow-only project made before they existed keeps its basis, so its finished run is not
    reported stale by an upgrade that changed nothing about its case.

    **The writer is the one that writes the case**: an `of14.fluid` snapshot is written by the
    energy writer (ADR-0027), so its `WRITER_VERSION` is the one that marks its runs stale.
    """
    from stokes.compile.coupled import simple as coupled_writer
    from stokes.compile.of14 import GPU_WRITER_VERSION, WRITER_VERSION, multi_region
    from stokes.compile.of14 import fluid as fluid_writer
    from stokes.compile.of14 import species as species_writer
    from stokes.compile.of14 import vof as free_surface_writer
    from stokes.compile.of14.radiation import basis as radiation_basis
    from stokes.run import zones

    writer = {
        fluid_writer.ENGINE: fluid_writer.WRITER_VERSION,
        species_writer.ENGINE: f"{fluid_writer.WRITER_VERSION}+species/1",
        free_surface_writer.ENGINE: free_surface_writer.WRITER_VERSION,
        # ADR-0062 M4: the GPU twins are written by the same two writers (the engine id is in
        # the basis besides, so a twin's run is never taken for its CPU engine's).
        "gpu.simple": GPU_WRITER_VERSION,
        "gpu.pimple": GPU_WRITER_VERSION,
        "gpu.fluid": fluid_writer.WRITER_VERSION,
        "gpu.vof": free_surface_writer.WRITER_VERSION,
        # ADR-0062 M4b: the same for the species twin; the adjoint twin keeps the default, as
        # `of14.adjoint` does.
        "gpu.species": f"{fluid_writer.WRITER_VERSION}+species/1",
        coupled_writer.ENGINE: coupled_writer.WRITER_VERSION,
        coupled_writer.GPU_ENGINE: coupled_writer.WRITER_VERSION,
    }.get(snap.engine, WRITER_VERSION)
    if snap.regions:
        writer = f"{multi_region.WRITER_VERSION}+{fluid_writer.WRITER_VERSION}"
        if snap.engine in coupled_writer.ENGINES:
            from stokes.compile.coupled import regions as coupled_regions

            writer = f"{coupled_regions.WRITER_VERSION}+{fluid_writer.WRITER_VERSION}"

    writer += radiation_basis(snap)
    physical_snapshot = asdict(snap)
    _prune_start_and_regions(snap, physical_snapshot)
    zones.prune(physical_snapshot)
    cores = physical_snapshot.pop("cores", 1)
    # The cell count is the mesh's, and the mesh basis is already in the hash below.
    physical_snapshot.pop("cells", None)
    # Only when on, so a run on an ordinary mesh keeps the basis it had before the flag existed.
    if not physical_snapshot.get("non_orthogonal"):
        physical_snapshot.pop("non_orthogonal", None)
    if not physical_snapshot.get("orthogonal"):
        physical_snapshot.pop("orthogonal", None)
    if not physical_snapshot.get("tetrahedral"):
        physical_snapshot.pop("tetrahedral", None)
    if not snap.energy:
        for name in ENERGY_FIELDS:
            physical_snapshot.pop(name, None)
    for name, off in (*TRANSIENT_CONTROL_DEFAULTS.items(), *ADJOINT_DEFAULTS.items()):
        if physical_snapshot.get(name) == off:
            physical_snapshot.pop(name, None)
    # Unset relaxation is the engine's own value, already decided by the writer's version.
    for name in RELAXATION_PARAMS:
        if physical_snapshot.get(name) is None:
            physical_snapshot.pop(name, None)
    # The pressure on the CPU is how every run before the setting was solved (ADR-0051).
    if physical_snapshot.get("pressure_solver") is None:
        physical_snapshot.pop("pressure_solver", None)
    # A Newtonian fluid's basis is the one from before the laws existed.
    for held in (
        physical_snapshot,
        *(r.get("fluid") for r in physical_snapshot.get("regions", ())),
    ):
        if held is not None and held.get("viscosity_law") is None:
            held.pop("viscosity_law", None)
    _prune_monitors(snap, physical_snapshot)
    _prune_species_and_patches(physical_snapshot)
    body: dict[str, Any] = {
        "writer": writer,
        "engine": engine_string,
        "mesh_basis": mesh_basis,
        "mesh_job": mesh_job,
        "snapshot": physical_snapshot,
    }
    if cores > 1:
        body["cores"] = cores
    text = json.dumps(_rounded(body), sort_keys=True, separators=(",", ":"))
    return hashlib.sha1(text.encode("utf-8"), usedforsecurity=False).hexdigest()


def _prune_monitors(snap: SolveSnapshot, physical_snapshot: dict[str, Any]) -> None:  # Any: asdict
    """Leave the user's monitors out of the basis where they change nothing about the run.

    **In only when there are some**, so a run made before they existed keeps its basis; with one
    added or changed, Solve runs again instead of handing back a run that never measured it. The
    stop rule counts only with a monitor that may stop the run."""
    if not snap.user_monitors:
        physical_snapshot.pop("user_monitors", None)
    for m in physical_snapshot.get("user_monitors") or ():
        m.pop("label", None)
        if not m["tolerance"]:
            m.pop("window", None)  # then only how many iterations the average covers
    if not any(m.tolerance > 0 for m in snap.user_monitors):
        physical_snapshot.pop("stop_rule", None)
    for region in physical_snapshot.get("regions") or ():
        for name in ("user_monitors", "stop_rule"):
            (region.get("fluid") or {}).pop(name, None)


def _prune_start_and_regions(snap: SolveSnapshot, body: dict[str, Any]) -> None:  # Any: asdict
    """Leave the starting fields and the regions out of the basis where there are none."""
    if snap.initial is None:  # at rest: how every run before the setting started
        body.pop("initial", None)
    elif not snap.initial.start_up:  # a given start from before the thicker fluid's was there
        body["initial"].pop("start_up", None)
    if snap.radiation is None:
        body.pop("radiation", None)
    _prune_two_phase(body)
    for region in body.get("regions") or ():
        _prune_region(region)
    if not snap.regions:
        # Only a multi-region case carries them (ADR-0042); every other basis is unchanged.
        body.pop("regions", None)
        body.pop("region_order", None)


def _prune_two_phase(body: dict[str, Any]) -> None:  # Any: asdict JSON
    """The two fluids of a free surface (ADR-0059): out for every other engine, and their names,
    which change nothing about the case, out for this one."""
    case = body.get("two_phase")
    if case is None:
        body.pop("two_phase", None)
        return
    for phase in ("heavy", "light"):
        case[phase].pop("label", None)


def _prune_region(region: dict[str, Any]) -> None:  # Any: asdict JSON
    """A fluid region's own snapshot keeps what it always hashed, less the unset fields added
    since (`CONDITION_FIELDS` and the starting fields)."""
    if not region.get("walls"):
        region.pop("walls", None)
    fluid = region.get("fluid")
    if not isinstance(fluid, dict):
        return
    for name in ("initial", "radiation"):
        if fluid.get(name) is None:
            fluid.pop(name, None)
    _prune_two_phase(fluid)
    for patch in fluid.get("patches") or ():
        for name in CONDITION_FIELDS:
            if patch.get(name) is None:
                patch.pop(name, None)


def _prune_species_and_patches(physical_snapshot: dict[str, Any]) -> None:  # Any: asdict JSON
    """Drop what is unset, so a basis made before a field existed stays the same.

    The species block is the species engine's only (ADR-0052); its mechanism enters by its
    digest, not its text. A patch's unset flow, thermal, turbulence, profile and composition
    values are left out.
    """
    if physical_snapshot.get("species") is None:
        physical_snapshot.pop("species", None)
    else:
        for name in ("chemkin", "thermo", "transport"):
            physical_snapshot["species"].pop(name, None)
        # The chemistry on the CPU is how every species run before the setting was solved.
        if physical_snapshot["species"].get("chemistry_solver") is None:
            physical_snapshot["species"].pop("chemistry_solver", None)
    for patch in physical_snapshot["patches"]:
        for name in (
            *THERMAL_FIELDS,
            *TURBULENCE_FIELDS,
            *FLOW_FIELDS,
            *PROFILE_FIELDS,
            *CONDITION_FIELDS,
            "composition",
        ):
            if patch.get(name) is None:
                patch.pop(name, None)


def _rounded(value: Any) -> Any:
    """Floats to twelve significant digits, so a serialisation round trip does not move the hash."""
    if isinstance(value, float):
        return float(f"{value:.12g}")
    if isinstance(value, dict):
        return {key: _rounded(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_rounded(item) for item in value]
    return value
