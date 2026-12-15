"""A session's case as Fast mode reads it (ADR-0047 decisions 3 and 4, addendum 2):
``case_from_session``.

**The same reading as a solve.** The bodies are the ones the regions hold, each its own zone as each
is its own mesh region (``stokes.mesh.conjugate.region_bodies``: fluids first, a body left out of
the simulation skipped). A fluid's viscosity and density are its region's material's at its
reference temperature, through ``material.evaluate`` as the solve snapshot does; an inlet's velocity
is worked out as the solver's case gets it (``normal`` is the speed against the tag's outward
normal, from ``tag.anchor``); temperatures and thermal walls are the boundary nodes' own
(``stokes.run.thermal``). So the preview and the real run start from one set-up, and a set-up the
solver would refuse (no material, a zero direction) is refused here with the solver's own error.

**The temperature is solved** when the case has more than one body (they exchange heat, as a
multi-region solve insists) or when the solver settings have the energy equation on.

What is Fast mode's own: every body must be an implicit part (its field is the geometry), and each
inlet and outlet must be one plane (``stokes.fast.ports``). The triangles of a port are the tag's
faces on the body's display mesh, selected as ``tag.anchor`` selects them. A wall held at a
temperature or given a heat flux is found the same way when it is flat; one that is not flat is the
condition of the rest of its body's outside.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from stokes.api.session import Session
from stokes.fast.case import FastCase, Zone
from stokes.fast.errors import (
    FastInvalid,
    FastNotImplicit,
    FastPortNotPlanar,
    FastUnsupportedBoundary,
)
from stokes.fast.ports import (
    INLET,
    OUTLET,
    WALL_FLUX,
    WALL_TEMPERATURE,
    Port,
    port_from_triangles,
)

#: The boundary kinds Fast mode models, and how: a port, or a wall (decision 4).
PORT_KINDS = {"velocity_inlet": INLET, "volume_flow_inlet": INLET, "pressure_outlet": OUTLET}
WALL_KINDS = frozenset({"wall"})


def _refuse_zones(project: Any) -> None:  # Any: Project
    """The lattice has no heat source, porous drag or turning frame (ADR-0057): a preview without
    one would show another flow, so it is refused by name."""
    from stokes.physics.zones.placement import placed_zones
    from stokes.physics.zones.support import WORDS

    for zone in placed_zones(project):
        raise FastInvalid(
            f"Fast mode cannot preview {WORDS[zone.node.type]} ({zone.node.name!r}): use Run, or "
            "delete the zone",
            details={"code": "fast.zone_unsupported", "zone": str(zone.node.id)},
        )


def case_from_session(session: Session) -> tuple[FastCase, float]:  # noqa: PLR0915 - one reading
    """The session's case for Fast mode, and the first fluid's density (kg/m3)."""
    from stokes.geometry.operations.implicit import body_of
    from stokes.geometry.opplan import implicit_recipe
    from stokes.implicit.graph import to_text
    from stokes.mesh.conjugate import region_bodies
    from stokes.run.snapshot import _evaluate, material_of_part
    from stokes.run.viscosity import viscosity_law

    project = session.require_project()
    _refuse_zones(project)
    held = region_bodies(project)
    if not held or held[0][1] == "solid":
        raise FastInvalid(
            "the case has no fluid region: make one (region.create) before starting Fast mode",
            details={"code": "setup.no_region"},
        )
    thermal = len(held) > 1 or _energy_on(project)
    solve_model, solve_family = _solve_turbulence(project)
    zones: list[Zone] = []
    parts: list[str] = []
    low = [float("inf")] * 3
    high = [float("-inf")] * 3
    smallest = 0.0
    for _node, kind, bodies, name in held:
        part = bodies[0]
        sdf = None
        body_smallest = 0.0
        if part.params.get("family") == "implicit":
            body = body_of(implicit_recipe(project, part))
            low_mm, high_mm = body.bounded()
            text = to_text(body.field())
            body_smallest = float(body.smallest) * 1e-3
        else:
            # An imported body: its field is sampled from its display mesh (addendum 11).
            sdf = _sampled(session, part)
            tris = sdf.triangles.reshape(-1, 3)
            low_mm, high_mm = tris.min(axis=0), tris.max(axis=0)
            text = ""  # its ``sdf`` line, once every zone's place in the buffer is known
        for axis in range(3):
            low[axis] = min(low[axis], float(low_mm[axis]) * 1e-3)
            high[axis] = max(high[axis], float(high_mm[axis]) * 1e-3)
        if kind == "solid":
            zones.append(
                replace(_solid_zone(session, project, part.id, name, text, thermal), sdf=sdf)
            )
        else:
            rho, mu = _evaluate(session, project, part.id)
            if viscosity_law(material_of_part(project, part.id), rho) is not None:
                raise FastInvalid(
                    f"Fast mode solves one constant viscosity; the fluid in {part.name!r} has one "
                    "that follows the strain rate. Use Run, or give it a constant viscosity",
                    details={"part": part.id},
                )
            if rho <= 0.0:
                raise FastInvalid(f"the fluid's density is {rho}; Fast mode needs a positive one")
            cp, kappa = _fluid_thermal(session, project, part.id) if thermal else (0.0, 0.0)
            zones.append(
                Zone(name, "fluid", text, nu=mu / rho, rho=rho, cp=cp, kappa=kappa, sdf=sdf)
            )
            if not smallest:
                smallest = body_smallest
        parts.append(part.id)
    zones = _place_sampled(zones)
    reacting = _reacting(session, project)
    if reacting is not None:
        thermal = True
    ports, zones = _boundaries(session, project, parts, zones, thermal, reacting)
    if reacting is not None:
        from stokes.fast.reacting import reacting_case

        ports, zones, flamelet = reacting_case(session, project, ports, zones)
    else:
        flamelet = None
    first = zones[0]
    keep_zones = len(zones) > 1 or thermal or any(z.sdf is not None for z in zones)
    flat = _flat_axis(project)
    depth = high[flat] - low[flat] if flat >= 0 else 0.0
    return (
        FastCase(
            field_text=first.field_text,
            low=(low[0], low[1], low[2]),
            high=(high[0], high[1], high[2]),
            ports=tuple(ports),
            nu=first.nu,
            smallest=smallest,
            label=held[0][2][0].path,
            zones=tuple(zones) if keep_zones else (),
            thermal=thermal,
            reacting=flamelet,
            solve_model=solve_model,
            solve_family=solve_family,
            flat=flat,
            depth=depth,
            time_means=_time_means(project),
        ),
        first.rho,
    )


def _sampled(session: Session, part: Any) -> Any:  # Any: a part Node in, an SdfSpec out
    """An imported body's sampling grid from its display mesh (``stokes.fast.sdf``)."""
    import numpy as np

    from stokes.fast.sdf import spec_for
    from stokes.geometry.store import GeometryStore

    mesh = GeometryStore.of(session).mesh(part.id)
    if mesh is None:
        raise FastInvalid(
            "a body of the case has no surface yet: wait for its import to finish",
            details={"part": part.id},
        )
    found = []
    for solid in mesh.solids:
        positions = np.asarray(solid.positions, dtype=np.float64).reshape(-1, 3)
        indices = np.asarray(solid.indices, dtype=np.int64).reshape(-1, 3)
        found.append(positions[indices] * 1000.0)  # m to the field's mm
    if not found:
        raise FastNotImplicit(
            f"{part.path} has no solid surface to sample: Fast mode needs a closed body",
            details={"part": part.id},
        )
    return spec_for(np.concatenate(found))


def _place_sampled(zones: list[Zone]) -> list[Zone]:
    """Each imported zone's ``sdf`` line, now that the order of the samples is known: zone order,
    the last zone's ending the masks' buffer."""
    from stokes.fast.sdf import field_text

    tail = 0
    out = list(zones)
    for index in range(len(out) - 1, -1, -1):
        spec = out[index].sdf
        if spec is None:
            continue
        tail += spec.count
        out[index] = replace(out[index], field_text=field_text(spec, tail))
    return out


def _reacting(session: Session, project: Any) -> Any:  # Any: Project in, a settings Node out
    """The solver settings when the solve is a reacting one (``of14.multicomponentFluid`` with a
    mechanism), else None."""
    from stokes.engines.model import SETTINGS_PATH

    settings = project.find(SETTINGS_PATH)
    if settings is None:
        return None
    engine = str(settings.params.get("engine") or "")
    if "multicomponent" not in engine:
        return None
    return settings


def _solve_turbulence(project: Any) -> tuple[str, str]:  # Any: Project
    """The solve's turbulence model and its family, ("", "") when the project has no solver
    settings or names a model the registry does not know."""
    from stokes.engines.model import SETTINGS_PATH
    from stokes.engines.turbulence import model

    settings = project.find(SETTINGS_PATH)
    if settings is None:
        return "", ""
    name = str(settings.params.get("turbulence") or "laminar")
    try:
        return name, model(name).family
    except ValueError:
        return "", ""


def _flat_axis(project: Any) -> int:  # Any: Project
    """The axis across the plane when the mesh settings make the case 2D planar (ADR-0031), so
    the preview solves the same 2D flow the mesh would; -1 otherwise. An axisymmetric case is
    previewed in 3D: the lattice has no wedge."""
    from stokes.mesh.model import SETTINGS_PATH
    from stokes.mesh.snapshot import _params
    from stokes.mesh.two_d import from_settings
    from stokes.model import registry

    settings = project.find(SETTINGS_PATH)
    if settings is None:
        return -1
    two = from_settings(_params(settings, registry))
    return two.normal if two is not None and two.planar else -1


def _time_means(project: Any) -> tuple[str, ...]:  # Any: Project
    """The boundaries whose values vary in time, which the steady preview holds at their means."""
    from stokes.physics.conditions.profiles import varying_in

    return tuple(
        node.name
        for node in project.root.walk()
        if getattr(node, "type", "") == "boundary" and varying_in(project, node)
    )


def _means(project: Any, node: Any) -> dict[str, float]:  # Any: Project and Node
    """The time-mean of each value of the boundary that varies in time (ADR-0022 addendum)."""
    from stokes.run.profiles import boundary_profiles

    return {name: p.time_mean() for name, p in boundary_profiles(project, node).items()}


def _energy_on(project: Any) -> bool:  # Any: Project
    from stokes.engines.model import SETTINGS_PATH

    settings = project.find(SETTINGS_PATH)
    return settings is not None and bool(settings.params.get("energy"))


def _fluid_thermal(session: Session, project: Any, part_id: str) -> tuple[float, float]:
    """A fluid's specific heat and conductivity, or the solve's own refusal."""
    from stokes.run.snapshot import _thermal_properties

    _material, cp, kappa = _thermal_properties(session, project, part_id)
    return float(cp), float(kappa)


def _solid_zone(
    session: Session, project: Any, part_id: str, name: str, text: str, thermal: bool
) -> Zone:
    from stokes.run.regions import _solid

    if not thermal:
        return Zone(name, "solid", text)
    rho, cp, kappa, _start = _solid(session, project, part_id, name)
    return Zone(name, "solid", text, rho=rho, cp=cp, kappa=kappa)


def _boundaries(
    session: Session,
    project: Any,
    parts: list[str],
    zones: list[Zone],
    thermal: bool,
    reacting: Any = None,  # Any: the solver settings Node of a reacting solve
) -> tuple[list[Port], list[Zone]]:  # Any: Project
    """Every boundary on the case's bodies: its port, a thermal wall, or nothing for a plain wall;
    refused otherwise. The zones come back with the condition of the rest of their outside."""
    ports: list[Port] = []
    for node in project.root.walk():
        if getattr(node, "type", "") != "boundary":
            continue
        tag = project.find(str(node.params.get("tag") or ""))
        if tag is None:
            continue
        for index, part_id in enumerate(parts):
            triangles = _tag_triangles(session, tag, part_id)
            if triangles.shape[0] == 0:
                continue  # a boundary on another body
            found = _boundary(session, node, tag, triangles, index, zones[index], thermal)
            if isinstance(found, list):
                ports.extend(found)
            elif isinstance(found, Port):
                ports.append(found)
            elif found is not None:
                zones[index] = found
    fluids = [i for i, zone in enumerate(zones) if zone.kind != "solid"]
    for index in fluids:
        name = zones[index].name
        if not any(p.kind == INLET and p.zone == index for p in ports):
            if len(fluids) == 1:
                raise FastInvalid(
                    "the case has no velocity inlet on the fluid: Fast mode needs one to drive "
                    "the flow",
                    details={"code": "fast.no_inlet"},
                )
            continue  # a fluid body with no opening is a sealed pocket: it rests, and conducts
        if not any(p.kind == OUTLET and p.zone == index for p in ports):
            raise FastInvalid(
                f"{name} has an inlet and no pressure outlet: the flow has nowhere to leave. Give "
                "it a pressure outlet",
                details={"code": "fast.no_outlet", "zone": name},
            )
    if not any(p.kind == INLET for p in ports):
        raise FastInvalid(
            "the case has no velocity inlet on a fluid: Fast mode needs one to drive the flow",
            details={"code": "fast.no_inlet"},
        )
    return ports, zones


def _boundary(
    session: Session,
    node: Any,  # Any: a boundary Node
    tag: Any,  # Any: a tag Node
    triangles: Any,  # Any: (n, 3, 3) ndarray
    index: int,
    zone: Zone,
    thermal: bool,
) -> Port | list[Port] | Zone | None:
    """One boundary on one body: a port, the zone with its outside's condition, or None. **An
    opening whose faces lie in several planes** (four tangential swirl ports under one boundary)
    is one port per plane, named ``boundary#1``, ``#2``...; a ``normal`` inlet's velocity is then
    along each plane's own normal."""
    from stokes.run.snapshot import _along_normal, _number, _unit, mean_speed

    kind = str(node.params.get("kind") or "wall")
    params = node.params
    if kind in WALL_KINDS:
        if str(params.get("shear") or "no_slip") == "slip":
            raise FastUnsupportedBoundary(
                f"{node.name} is a slip wall; Fast mode models no-slip walls only for now",
                details={"boundary": node.id, "kind": kind},
            )
        if str(params.get("shear")) in ("moving", "rotating"):
            raise FastUnsupportedBoundary(
                f"{node.name} is a {params.get('shear')} wall; Fast mode models walls that stand "
                "still only for now",
                details={"boundary": node.id, "kind": kind},
            )
        return _thermal_wall(session, node, tag, triangles, index, zone) if thermal else None
    if kind not in PORT_KINDS or zone.kind == "solid":
        raise FastUnsupportedBoundary(
            f"{node.name} is a {kind.replace('_', ' ')}; Fast mode models velocity inlets, "
            "pressure outlets and no-slip walls for now",
            details={
                "boundary": node.id,
                "kind": kind,
                "supported": sorted([*PORT_KINDS, *WALL_KINDS]),
            },
        )
    outward = _outward(session, tag.id)
    # One plane (the rule ``port_from_triangles`` applies, rim slivers allowed) is one port; an
    # opening on several planes, such as a burner's tangential slots, is one port per plane.
    groups = [triangles] if _one_plane(triangles) else planar_groups(triangles)
    if len(groups) > 1:
        out: list[Port] = []
        for number, group in enumerate(groups, start=1):
            piece = _boundary_piece(session, node, kind, group, index, zone, thermal, number)
            out.append(piece)
        return out
    # A value that varies in time is held at its time-mean: the preview is steady.
    means = _means(session.require_project(), node)
    if kind in ("velocity_inlet", "volume_flow_inlet"):
        if kind == "volume_flow_inlet":
            direction, speed = "normal", mean_speed(session, node, str(node.name))
        else:
            direction = str(params.get("direction") or "normal")
            speed = means.get("velocity", _number(params.get("velocity")))
        if direction == "components":
            velocity = (
                _number(params.get("velocity_x")),
                _number(params.get("velocity_y")),
                _number(params.get("velocity_z")),
            )
        elif direction == "vector":
            unit = _unit(params.get("direction_vector"))
            velocity = (unit[0] * speed, unit[1] * speed, unit[2] * speed)
        else:
            velocity = _along_normal(session, node, speed)
        temperature = (
            means.get("temperature", _number(params.get("temperature"))) if thermal else 0.0
        )
        return port_from_triangles(
            triangles,
            node.name,
            INLET,
            outward,
            velocity=velocity,
            zone=index,
            temperature=temperature if temperature > 0.0 else None,
        )
    gauge = means.get("pressure", _number(params.get("pressure")))
    pressure = gauge / zone.rho  # gauge Pa to kinematic m2/s2
    return port_from_triangles(triangles, node.name, OUTLET, outward, pressure=pressure, zone=index)


#: How far apart two faces' unit normals (and their planes, in metres) may be and still be one
#: plane of a split opening.
PLANE_NORMAL_TOLERANCE = 0.035  # about ports.PLANAR_DEGREES (2 degrees)
PLANE_OFFSET_TOLERANCE = 1e-4


def _one_plane(triangles: Any) -> bool:  # Any: (n, 3, 3) ndarray
    """Whether the triangles pass the port rule's planarity check as one opening."""
    try:
        port_from_triangles(triangles, "probe", INLET, None)
    except FastPortNotPlanar:
        return False
    return True


def planar_groups(triangles: Any) -> list[Any]:  # Any: (n, 3, 3) ndarray in, a list of them out
    """The triangles split into planes: grouped by normal and offset, then by connection-free
    position (two coplanar pieces apart, such as two ports on one wall, stay one port; the port's
    mask holds both)."""
    import numpy as np

    tris = np.asarray(triangles, dtype=np.float64)
    if tris.shape[0] == 0:
        return [tris]
    cross = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    length = np.linalg.norm(cross, axis=1)
    normals = cross / np.maximum(length, 1e-30)[:, None]
    centres = tris.mean(axis=1)
    offsets = np.einsum("ij,ij->i", normals, centres)
    groups: list[list[int]] = []
    keys: list[tuple[Any, float]] = []  # Any: a normal
    for i in np.argsort(-length):
        if length[i] <= 1e-30:
            continue
        for g, (normal, offset) in enumerate(keys):
            if (
                float(np.linalg.norm(normals[i] - normal)) < PLANE_NORMAL_TOLERANCE
                and abs(float(offsets[i]) - offset) < PLANE_OFFSET_TOLERANCE
            ):
                groups[g].append(int(i))
                break
        else:
            keys.append((normals[i], float(offsets[i])))
            groups.append([int(i)])
    return [tris[sorted(g)] for g in groups]


def _boundary_piece(
    session: Session,
    node: Any,  # Any: a boundary Node
    kind: str,
    triangles: Any,  # Any: (n, 3, 3) ndarray, one plane
    index: int,
    zone: Zone,
    thermal: bool,
    number: int,
) -> Port:
    """One plane of an opening that has several."""
    import numpy as np

    from stokes.run.snapshot import _number, _unit, mean_speed

    params = node.params
    means = _means(session.require_project(), node)
    cross = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0]).sum(0)
    outward = cross / max(float(np.linalg.norm(cross)), 1e-30)
    out = (float(outward[0]), float(outward[1]), float(outward[2]))
    name = f"{node.name}#{number}"
    if kind in ("velocity_inlet", "volume_flow_inlet"):
        if kind == "volume_flow_inlet":
            direction, speed = "normal", mean_speed(session, node, str(node.name))
        else:
            direction = str(params.get("direction") or "normal")
            speed = means.get("velocity", _number(params.get("velocity")))
        if direction == "components":
            velocity = (
                _number(params.get("velocity_x")),
                _number(params.get("velocity_y")),
                _number(params.get("velocity_z")),
            )
        elif direction == "vector":
            unit = _unit(params.get("direction_vector"))
            velocity = (unit[0] * speed, unit[1] * speed, unit[2] * speed)
        else:
            velocity = (-out[0] * speed, -out[1] * speed, -out[2] * speed)
        temperature = (
            means.get("temperature", _number(params.get("temperature"))) if thermal else 0.0
        )
        return port_from_triangles(
            triangles,
            name,
            INLET,
            out,
            velocity=velocity,
            zone=index,
            temperature=temperature if temperature > 0.0 else None,
        )
    gauge = means.get("pressure", _number(params.get("pressure")))
    return port_from_triangles(triangles, name, OUTLET, out, pressure=gauge / zone.rho, zone=index)


def boundary_name(port_name: str) -> str:
    """The boundary a port came from: ``swirl_air#3`` is ``swirl_air``'s third plane."""
    head, sep, tail = port_name.rpartition("#")
    return head if sep and tail.isdigit() else port_name


def _thermal_wall(
    session: Session, node: Any, tag: Any, triangles: Any, index: int, zone: Zone
) -> Port | Zone | None:  # Any: Nodes and an ndarray
    """A wall's temperature condition: nothing for an adiabatic one, a thermal wall when its faces
    are one plane, else the condition of the rest of the body's outside."""
    from stokes.run.thermal import thermal_values

    values = thermal_values(node.params, "wall", node.name)
    mode = str(values.get("thermal") or "zeroGradient")
    if mode == "zeroGradient":
        return None
    temperature = float(values.get("temperature") or 0.0)
    flux = float(values.get("heat_flux") or 0.0)
    try:
        if mode == "fixedValue":
            return port_from_triangles(
                triangles,
                node.name,
                WALL_TEMPERATURE,
                _outward(session, tag.id),
                zone=index,
                temperature=temperature,
            )
        return port_from_triangles(
            triangles, node.name, WALL_FLUX, _outward(session, tag.id), zone=index, heat_flux=flux
        )
    except FastPortNotPlanar:
        if zone.wall != "adiabatic":
            raise FastUnsupportedBoundary(
                f"{zone.name} has two heated walls that are not flat ({node.name} is the second); "
                "Fast mode takes one condition for the curved outside of a body, and flat faces "
                "of their own",
                details={"boundary": node.id, "zone": zone.name},
            ) from None
        if mode == "fixedValue":
            return replace(zone, wall="temperature", wall_value=temperature)
        return replace(zone, wall="heat_flux", wall_value=flux)


def offset_metres(value: Any) -> float | None:  # Any: a number, a quantity's text, or None
    """A plane's offset in metres: a bare number is metres, text is a length (``"2 [mm]"``), as the
    section and slice commands read theirs."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise FastInvalid("the plane's offset is a length, not a switch", details={"offset": value})
    if isinstance(value, int | float):
        return float(value)
    from stokes.errors import StokesError
    from stokes.units import dimension, parse_quantity, to_si

    length = dimension("length")
    try:
        return float(to_si(parse_quantity(str(value), length), length))
    except (StokesError, ValueError) as exc:
        raise FastInvalid(
            f"the plane's offset is a length, such as 2 [mm]; got {value!r} ({exc})",
            details={"offset": str(value)},
        ) from exc


def _tag_triangles(session: Session, tag: Any, part_id: str) -> Any:  # Any: Node in, ndarray out
    """The tag's triangles on one body (``(n, 3, 3)``, metres), selected as ``tag.anchor`` selects
    them."""
    import numpy as np

    from stokes.api.commands.selection import _member_triangles, _members
    from stokes.geometry.store import GeometryStore
    from stokes.geometry.topology import part_face_count

    store = GeometryStore.of(session)
    found = []
    for member in _members(tag):
        if member.part != part_id:
            continue
        mesh = store.mesh(member.part)
        if mesh is None:
            raise FastInvalid(
                "a body of the case has no surface yet: wait for its operation to finish",
                details={"part": part_id},
            )
        count = part_face_count(mesh)
        ids = np.arange(count, dtype=np.int64) if member.whole else member.ids(None)
        ids = ids[(ids >= 0) & (ids < count)]
        if ids.size:
            found.append(_member_triangles(mesh, ids, member.whole))
    return np.concatenate(found) if found else np.zeros((0, 3, 3))


def _outward(session: Session, tag_id: str) -> tuple[float, float, float] | None:
    """The tag's normal out of the part (``tag.anchor``), or None when it has none."""
    from stokes.run.snapshot import _anchor

    normal = _anchor(session, tag_id).get("normal")
    if not normal or len(normal) != 3:
        return None
    return (float(normal[0]), float(normal[1]), float(normal[2]))
