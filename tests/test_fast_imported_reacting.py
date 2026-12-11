"""Fast mode's imported bodies and reacting preview (ADR-0047 addendum 11): the sampled distance
field, openings split into planes, and the equilibrium flamelet table. ``gpu`` tests are skipped
without a hardware adapter (``tests/conftest.py``)."""

from __future__ import annotations

import importlib.util
import math

import numpy as np
import pytest

from stokes.api.fast_inputs import boundary_name, planar_groups
from stokes.fast.errors import FastInvalid
from stokes.fast.reacting import TABLE_ROWS, Flamelet, from_reply
from stokes.fast.sdf import compile_sampled, field_text, sample_numpy, spec_for, stack
from stokes.fast.wgsl import _f32, compile_field


def _box(half: float) -> np.ndarray:
    """A closed cube of side ``2 half`` (mm), twelve outward triangles."""
    v = np.array([[x, y, z] for z in (-half, half) for y in (-half, half) for x in (-half, half)])
    quads = [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)]
    tris = []
    for a, b, c, d in quads:
        tris += [(a, b, c), (a, c, d)]
    return v[np.array(tris)]


def _grid_points(spec):  # type: ignore[no-untyped-def]  # test helper
    nx, ny, nz = spec.dims
    k, j, i = np.meshgrid(np.arange(nz), np.arange(ny), np.arange(nx), indexing="ij")
    return np.stack([i.ravel(), j.ravel(), k.ravel()], 1) * spec.spacing + np.asarray(spec.origin)


def test_a_sampled_cube_is_its_signed_distance() -> None:
    spec = spec_for(_box(5.0), max_samples=4000)
    values = sample_numpy(spec)
    points = _grid_points(spec)
    exact = np.max(np.abs(points) - 5.0, axis=1)  # exact inside; a lower bound outside
    inside = exact < 0
    assert inside.any() and (~inside).any()
    assert np.all(values[inside] < 0) and np.all(values[~inside] >= 0)
    assert np.allclose(values[inside], exact[inside], atol=1e-6)
    # Outside along an axis the distance is exact as well.
    on_axis = (~inside) & (np.sum(np.abs(points) > 5.0, axis=1) == 1)
    assert np.allclose(values[on_axis], exact[on_axis], atol=1e-6)


def test_the_grid_fits_its_budget_with_a_margin() -> None:
    spec = spec_for(_box(10.0), max_samples=20_000)
    assert spec.count <= 20_000
    assert all(o < -10.0 for o in spec.origin)
    top = np.asarray(spec.origin) + (np.asarray(spec.dims) - 1) * spec.spacing
    assert np.all(top > 10.0)
    with pytest.raises(FastInvalid):
        spec_for(np.zeros((0, 3, 3)))


def test_a_sampled_field_compiles_to_a_masks_read() -> None:
    spec = spec_for(_box(5.0), max_samples=4000)
    text = field_text(spec, spec.count + 7)
    wgsl = compile_field(text)
    assert "fn phi(p: vec3f) -> f32" in wgsl
    assert f"arrayLength(&masks) - {spec.count + 7}u" in wgsl
    with pytest.raises(FastInvalid):
        compile_sampled("sdf 1 2 2 2 0 0 0 1 x", _f32)  # tail shorter than the samples
    with pytest.raises(FastInvalid):
        compile_field("sdf nonsense")
    words = stack([np.array([1.5, -2.0], np.float32)])
    assert words.dtype == np.uint32 and words.view(np.float32).tolist() == [1.5, -2.0]


def test_an_opening_in_four_planes_is_four_ports() -> None:
    """Four tangential ports under one boundary: one group per plane, two coplanar pieces one."""
    square = np.array([[[0, 0, 0], [1, 0, 0], [1, 1, 0]], [[0, 0, 0], [1, 1, 0], [0, 1, 0]]], float)
    pieces = []
    for angle in (0.0, 90.0, 180.0, 270.0):
        r = np.radians(angle)
        rot = np.array([[np.cos(r), 0, np.sin(r)], [0, 1, 0], [-np.sin(r), 0, np.cos(r)]])
        pieces.append((square + np.array([0, 0, 5])) @ rot.T)
    groups = planar_groups(np.concatenate(pieces))
    assert len(groups) == 4 and all(g.shape[0] == 2 for g in groups)
    twin = np.concatenate([square, square + np.array([3, 0, 0])])
    assert len(planar_groups(twin)) == 1
    assert boundary_name("swirl_air#3") == "swirl_air"
    assert boundary_name("inlet#a") == "inlet#a"
    assert boundary_name("outlet") == "outlet"


def _reply(points: int = 32) -> dict[str, object]:
    z = np.linspace(0, 1, points) ** 3
    temperature = 300 + 2000 * np.exp(-(((z - 0.03) / 0.05) ** 2))
    rho = 1.2 * 300 / temperature
    return {
        "z": z.tolist(),
        "T": temperature.tolist(),
        "rho": rho.tolist(),
        "mu": (1.8e-5 * (temperature / 300) ** 0.7).tolist(),
        "alpha": (2.2e-5 * (temperature / 300) ** 1.7).tolist(),
        "Y": {"H2O": (0.25 * (temperature - 300) / 2000).tolist(), "N2": (1 - z).tolist()},
        "z_st": 0.0285,
    }


def test_the_flamelet_table_is_what_the_shaders_read() -> None:
    """A header, then ``VARIANCE_LEVELS`` columns of ``TABLE_ROWS`` rows; column 0 is the flamelet
    itself (no sub-grid variance), and the shaders' constants are the module's."""
    from stokes.fast import wgsl
    from stokes.fast.reacting import VARIANCE_CONSTANT, VARIANCE_LEVELS, VARIANCE_MAX

    assert (wgsl.REACT_ROWS, wgsl.REACT_LEVELS) == (TABLE_ROWS, VARIANCE_LEVELS)
    assert wgsl.REACT_VARIANCE_MAX == VARIANCE_MAX and wgsl.SCHMIDT_REACT == 0.7
    flamelet = from_reply(_reply(), "fuel", "air", "d")
    table = flamelet.gpu_table(0.25)
    assert table.shape == (1 + TABLE_ROWS * VARIANCE_LEVELS, 4) == (wgsl.REACT_WORDS, 4)
    assert table.dtype == np.float32
    assert tuple(table[0]) == pytest.approx((0.25, TABLE_ROWS, VARIANCE_LEVELS, VARIANCE_CONSTANT))
    column0 = table[1 : 1 + TABLE_ROWS]
    z = np.linspace(0, 1, TABLE_ROWS) ** 3
    assert column0[0] == pytest.approx([1.0, 1.0, 1.0, 1.0], rel=1e-5)
    assert column0[:, 0] == pytest.approx(
        np.interp(z, flamelet.z, flamelet.rho) / flamelet.rho[0], rel=1e-4
    )
    temperature = np.interp(z, flamelet.z, flamelet.temperature) / flamelet.temperature[0]
    assert column0[:, 2] == pytest.approx(temperature, rel=1e-4)
    fields = flamelet.fields(np.array([0.0, 0.03, 1.0, 1.5]))
    assert set(fields) == {"Z", "T", "H2O"}
    assert fields["Z"][-1] == 1.0
    assert fields["T"][1] == pytest.approx(flamelet.peak, rel=0.02)
    assert flamelet.summary()["z_st"] == 0.0285


def test_an_inlet_brings_its_own_streams_density() -> None:
    """A reacting inlet's mass flux is its velocity in its stream's density (over the oxidiser's),
    whatever the cell next to it holds: the fuel's at Z 1, the oxidiser's 1."""
    from stokes.fast.reacting import stream_density

    flamelet = from_reply(_reply(), "fuel", "air", "d")
    assert stream_density(flamelet, 0.0) == 1.0
    assert stream_density(flamelet, 1.0) == pytest.approx(flamelet.rho[-1] / flamelet.rho[0])


def test_a_flames_burnt_outflow_is_its_inlets_mass_over_the_outlets_at_the_flames_density() -> None:
    """``hot_speed``: two facing inlets of 1 cm2 at 0.1 m/s (the fuel at its own density) leaving
    through 1 cm2 of outlet at the flame's density; nothing without an outlet."""
    from dataclasses import replace

    from stokes.fast.ports import INLET, OUTLET, port_from_triangles
    from stokes.fast.reacting import hot_speed

    def square(x: float) -> np.ndarray:
        p = [(x, 0.0, 0.0), (x, 0.01, 0.0), (x, 0.01, 0.01), (x, 0.0, 0.01)]
        return np.array([[p[0], p[1], p[2]], [p[0], p[2], p[3]]])

    flamelet = from_reply(_reply(), "fuel", "air", "d")
    fuel = port_from_triangles(square(0.0), "f", INLET, (-1, 0, 0), velocity=(0.1, 0, 0))
    air = port_from_triangles(square(0.1), "a", INLET, (1, 0, 0), velocity=(-0.1, 0, 0))
    out = port_from_triangles(square(0.05), "o", OUTLET, (1, 0, 0))
    fuel = replace(fuel, density=0.5)
    burnt = flamelet.rho[np.argmax(flamelet.temperature)] / flamelet.rho[0]
    assert hot_speed((fuel, air, out), flamelet) == pytest.approx(0.1 * 1.5 / burnt)
    assert hot_speed((fuel, air), flamelet) == 0.0


def test_a_reacting_inlet_holds_its_mixture_fraction_on_its_face() -> None:
    """The scalar's step holds the cells next to an inlet at its value only where nothing reacts;
    a reacting case's inlet face holds ``Z_in`` as OpenFOAM's ``fixedValue`` does (the inflow's
    ``u Z_in`` and conduction over half a cell) and the cell is solved, so fuel that diffuses
    back to the burner is not taken up by a whole layer held at the coflow's value."""
    from stokes.fast.wgsl import thermal_shader

    text = thermal_shader(8, 8)
    assert "portF(adj - 1u, 3u) < 0.5 && !react" in text
    assert "react && wall >= 0 && portF(u32(wall), 3u) < 0.5" in text
    assert "acc += 2.0 * kc * (portF(u32(wall), 24u) - tc);" in text


def test_the_flames_mass_source_carries_no_momentum() -> None:
    """The lattice gains the flame's expansion as mass alone: each population takes its weight's
    share of ``src``, with no velocity term (the momentum equation has no source)."""
    from stokes.fast.kernel import step_shader

    text = step_shader([(compile_field("_0 var-x"), False)], 8, 8)
    assert "if (react && src != 0.0)" in text
    assert "let ug" not in text and "o1 += 0.05555555555555555 * src;" in text


def test_the_lattice_step_takes_an_inlets_density_and_keeps_its_own_stress() -> None:
    """The reacting step's inlet links and inlet layer read the port's stream density (word 26),
    and its viscous stress is the populations' own plus the smooth correction from the density's
    gradient: no central-difference stress in place of the populations', no bulk term removed."""
    from stokes.fast.kernel import step_shader

    text = step_shader([(compile_field("_0 var-x"), False)], 8, 8)
    assert "portF(u32(port), 26u)" in text and "portF(adj - 1u, 26u)" in text
    assert "rhoGradOf(id, code, rr)" in text and "fn rhoGradOf" in text
    assert "pxx += cc * 2.0 * u.x * gr.x" in text
    assert "let sc = -te / 3.0 * rr;" not in text


def test_a_sub_grid_variance_spreads_the_flame_over_its_beta_pdf() -> None:
    """At the stoichiometric mean the table's temperature falls as the variance grows (part of the
    cell is too lean or too rich to burn) and its density rises; at the streams themselves nothing
    changes. The beta quadrature holds the mean and the variance it is asked for."""
    from stokes.fast.reacting import VARIANCE_LEVELS, beta_weights, variance_levels

    reply = _reply(64)
    z = np.asarray(reply["z"])
    temperature = 300 + 2000 * np.exp(-(((z - 0.03) / 0.015) ** 2))  # 337 K in the air, 300 K fuel
    reply |= {"T": temperature.tolist(), "rho": (1.2 * 300 / temperature).tolist()}
    flamelet = from_reply(reply, "fuel", "air", "pdf")
    table = flamelet.gpu_table(0.0)[1:].reshape(VARIANCE_LEVELS, TABLE_ROWS, 4)
    z = np.linspace(0, 1, TABLE_ROWS) ** 3
    peak = int(np.argmin(np.abs(z - 0.03)))
    assert (np.diff(table[:, peak, 2]) < 0).all()  # T over T_ox along the variance
    assert (np.diff(table[:, peak, 0]) > 0).all()  # rho over rho_ox
    assert table[:, 0, 0] == pytest.approx(1.0, rel=1e-4)
    assert table[:, -1, 0] == pytest.approx(table[0, -1, 0], rel=1e-4)
    weights, nodes = beta_weights(z[[20, 60, 100]], variance_levels())
    mean = weights @ nodes
    var = weights @ nodes**2 - mean**2
    zm = z[[20, 60, 100]]
    assert mean == pytest.approx(np.broadcast_to(zm, mean.shape), rel=0.01, abs=1e-4)
    target = variance_levels()[:, None] * zm * (1 - zm)
    assert var == pytest.approx(target, rel=0.03, abs=1e-7)
    hot = flamelet.fields(np.array([0.03, 0.03]), np.array([0.0, 0.5]))
    assert hot["T"][1] < hot["T"][0] - 300 and hot["Zvar"][1] == pytest.approx(0.5 * 0.03 * 0.97)


def test_the_variance_on_a_plane_is_the_shaders_gradient_model() -> None:
    """A ramp in Z across a plane of cells: ``S = C_V |dZ|^2 / (Z (1 - Z))`` from central
    differences, one-sided and halved at the plane's edge; across the neighbouring planes too."""
    from stokes.fast.reacting import VARIANCE_CONSTANT, plane_variance

    ramp = np.tile(0.3 + 0.01 * np.arange(8.0), (5, 1))  # dZ = 0.01 a cell along the first axis
    fluid = np.ones(ramp.shape, bool)
    sv = plane_variance(ramp, ramp, ramp, fluid)
    inner = VARIANCE_CONSTANT * 0.01**2 / (ramp * (1 - ramp))
    assert sv[2, 1:-1] == pytest.approx(inner[2, 1:-1], rel=1e-9)
    assert sv[2, 0] == pytest.approx(inner[2, 0] / 4, rel=1e-9)
    across = plane_variance(ramp - 0.02, ramp, ramp + 0.02, fluid)
    assert across[2, 3] == pytest.approx(inner[2, 3] * 5, rel=1e-9)


def test_a_malformed_flamelet_table_is_refused() -> None:
    bad = _reply()
    bad["rho"] = [0.0] * 32
    with pytest.raises(FastInvalid):
        from_reply(bad, "f", "o", "d")
    short = _reply()
    short["T"] = [300.0] * 3
    with pytest.raises(FastInvalid):
        from_reply(short, "f", "o", "d")
    assert isinstance(from_reply(_reply(), "f", "o", "d"), Flamelet)


@pytest.mark.skipif(importlib.util.find_spec("cantera") is None, reason="needs Cantera")
def test_hydrogen_in_air_burns_at_its_adiabatic_temperature() -> None:
    """The worker's table for H2 / air at 300 K: the adiabatic flame temperature (about 2400 K
    with dissociation) at the stoichiometric mixture fraction 0.0285. Through the materials worker,
    as the preview asks for it: Cantera stays out of this process (``test_materials_packaging``)."""
    from stokes.physics.materials import worker

    streams = {
        "type": "flamelet",
        "source": "h2o2",
        "fuel": {"T": 300.0, "Y": {"H2": 1.0}},
        "oxidiser": {"T": 300.0, "Y": {"O2": 0.233, "N2": 0.767}},
    }
    reply = worker.request(streams, timeout=300.0)
    table = from_reply(reply, "fuel", "air", "h2")
    assert reply["z_st"] == pytest.approx(0.0285, rel=0.02)
    assert 2350 < table.peak < 2450
    assert table.z[int(np.argmax(table.temperature))] == pytest.approx(0.031, abs=0.006)
    assert {"H2O", "OH"} <= set(table.shown)
    frozen = from_reply(worker.request({**streams, "react": False}, timeout=300.0), "f", "o", "x")
    assert frozen.peak < 310


@pytest.mark.skipif(importlib.util.find_spec("cantera") is None, reason="needs Cantera")
def test_a_pilot_of_burnt_gas_enters_at_its_own_mixture_fraction() -> None:
    """Sandia flame D's pilot (TNF documentation: burnt lean CH4/air at 1880 K, F = 0.27 by C and H)
    between its main jet (25 % CH4 in air by volume) and air: Bilger's mixture fraction on the two
    streams is 0.27."""
    from stokes.physics.materials import worker

    pilot = {
        "N2": 0.7342, "O2": 0.0540, "H2O": 0.0942, "CO2": 0.1098, "CO": 4.07e-3, "OH": 2.8e-3,
        "H2": 1.29e-4, "H": 2.48e-5,
    }  # fmt: skip
    reply = worker.request(
        {
            "type": "flamelet",
            "source": "gri30",
            "fuel": {"T": 294.0, "Y": {"CH4": 0.1561, "O2": 0.1966, "N2": 0.6473}},
            "oxidiser": {"T": 291.0, "Y": {"O2": 0.233, "N2": 0.767}},
            "others": [{"T": 1880.0, "Y": pilot}],
        },
        timeout=300.0,
    )
    table = from_reply(reply, "jet", "air", "d")
    assert table.others_z == pytest.approx((0.27,), abs=0.01)
    assert reply["z_st"] == pytest.approx(0.351, abs=0.005)


@pytest.mark.skipif(importlib.util.find_spec("cantera") is None, reason="needs Cantera")
def test_a_strained_flamelet_burns_below_equilibrium_and_cooler_with_strain() -> None:
    """With a strain the table is a counter-flow flame's (unity Lewis): its peak sits below the
    equilibrium 2400 K by the heat the reaction zone loses to its sides, more so the harder it is
    strained (Cantera, h2o2, 293 K: about 2330 K at 10 1/s and 2160 K at 100 1/s), and its ends
    are the two streams."""
    from stokes.physics.materials import worker

    streams = {
        "type": "flamelet",
        "source": "h2o2",
        "fuel": {"T": 293.0, "Y": {"H2": 1.0}},
        "oxidiser": {"T": 293.0, "Y": {"O2": 0.233, "N2": 0.767}},
    }
    peaks = []
    for strain in (10.0, 100.0):
        reply = worker.request({**streams, "strain": strain}, timeout=300.0)
        assert reply["model"] == "strained" and reply["strain"] == strain
        table = from_reply(reply, "fuel", "air", "h2")
        assert table.model == "strained"
        assert table.temperature[0] == pytest.approx(293.0) == table.temperature[-1]
        assert table.species["H2"][-1] == pytest.approx(1.0)
        peaks.append(table.peak)
    assert 2250 < peaks[0] < 2380 and 2080 < peaks[1] < 2240


def test_the_case_strain_is_the_closing_speed_over_the_gap() -> None:
    """Counter-flow inlets 20 mm apart at 0.1 m/s each: 10 1/s; it is clamped to STRAIN_RANGE."""
    from stokes.fast.ports import INLET, Port
    from stokes.fast.reacting import STRAIN_RANGE, case_strain

    def port(x: float, u: float) -> Port:
        return Port(
            name=f"p{x}",
            kind=INLET,
            origin=(x, 0.0, 0.0),
            normal=(1.0, 0.0, 0.0),
            u=(0.0, 1.0, 0.0),
            v=(0.0, 0.0, 1.0),
            u_min=0.0,
            v_min=0.0,
            pixel=1e-3,
            mask=np.ones((1, 1), np.uint8),
            area=1e-6,
            velocity=(u, 0.0, 0.0),
        )

    assert case_strain([port(0.0, 0.1)], [port(0.02, -0.1)]) == pytest.approx(10.0)
    assert case_strain([port(0.0, 0.01)], [port(0.02, -0.01)]) == STRAIN_RANGE[0]
    assert case_strain([port(0.0, 100.0)], [port(0.02, -100.0)]) == STRAIN_RANGE[1]


def _facing_port(x: float, normal: float, velocity: tuple[float, float, float]):  # type: ignore[no-untyped-def]  # test helper
    from stokes.fast.ports import INLET, Port

    return Port(
        name=f"p{x}",
        kind=INLET,
        origin=(x, 0.0, 0.0),
        normal=(normal, 0.0, 0.0),
        u=(0.0, 1.0, 0.0),
        v=(0.0, 0.0, 1.0),
        u_min=0.0,
        v_min=0.0,
        pixel=1e-3,
        mask=np.ones((1, 1), np.uint8),
        area=1e-6,
        velocity=velocity,
    )


def test_inlets_that_face_each_other_are_the_cases_own_counter_flow() -> None:
    """Fuel in at x = 0 and air in at x = 20 mm, their normals out of the fluid: a counter-flow
    20 mm wide at their own speeds. Inlets side by side, facing away, or blowing across their
    planes are not one."""
    from stokes.fast.reacting import opposed_inlets

    fuel = _facing_port(0.0, -1.0, (0.1, 0.0, 0.0))
    air = _facing_port(0.02, 1.0, (-0.3, 0.0, 0.0))
    found = opposed_inlets([fuel], [air])
    assert found is not None
    assert found["width"] == pytest.approx(0.02)
    assert found["u_fuel"] == pytest.approx(0.1) and found["u_ox"] == pytest.approx(0.3)
    beside = _facing_port(0.02, -1.0, (0.3, 0.0, 0.0))
    assert opposed_inlets([fuel], [beside]) is None
    away = _facing_port(-0.02, 1.0, (-0.3, 0.0, 0.0))  # on the far side of the fuel's plane
    assert opposed_inlets([fuel], [away]) is None
    across = _facing_port(0.02, 1.0, (0.0, 0.3, 0.0))
    assert opposed_inlets([fuel], [across]) is None


def test_the_table_carries_its_flames_scalar_dissipation_and_gap() -> None:
    reply = {**_reply(), "model": "counterflow", "strain": 10.0, "chi_st": 0.24, "width": 0.02}
    table = from_reply(reply, "fuel", "air", "d")
    assert table.chi_st == 0.24 and table.gap == 0.02
    summary = table.summary()
    assert summary["chi_st"] == 0.24
    assert "20 mm gap" in summary["model"] and "counter-flow" in summary["model"]


@pytest.mark.skipif(importlib.util.find_spec("cantera") is None, reason="needs Cantera")
def test_the_cases_own_counter_flow_is_cooler_than_a_free_flame_at_its_strain() -> None:
    """Hydrogen and air 20 mm apart at 0.1 m/s each (OpenFOAM's counterFlowFlame2D arrangement):
    the flame in that gap peaks near 2277 K, as Cantera's own counter-flow in it does and within
    a few kelvin of OpenFOAM's 2266 K, where the equal-momentum flame at the same global strain in
    its wider domain reads 2326 K. The reply gives the flame's scalar dissipation at
    stoichiometry (0.24 1/s) and the gap."""
    from stokes.physics.materials import worker

    streams = {
        "type": "flamelet",
        "source": "h2o2",
        "fuel": {"T": 293.0, "Y": {"H2": 1.0}},
        "oxidiser": {"T": 293.0, "Y": {"O2": 0.233, "N2": 0.767}},
        "strain": 10.0,
    }
    free = from_reply(worker.request(streams, timeout=300.0), "fuel", "air", "a")
    own = worker.request(
        {**streams, "counterflow": {"width": 0.02, "u_fuel": 0.1, "u_ox": 0.1}}, timeout=300.0
    )
    table = from_reply(own, "fuel", "air", "b")
    assert free.model == "strained" and table.model == "counterflow"
    assert table.gap == pytest.approx(0.02) and table.strain == pytest.approx(10.0)
    assert 2255 < table.peak < 2300 < free.peak
    assert table.chi_st == pytest.approx(0.24, rel=0.1)
    assert free.chi_st == pytest.approx(0.17, rel=0.15)
    # Past the flame's own range (Z reached 0.65 here) the table mixes its last state into the
    # fuel, so the water falls smoothly to none in pure hydrogen.
    water = table.species["H2O"][table.z > 0.6]
    assert water[-1] == 0.0 and (np.diff(water) <= 1e-12).all() and water.max() < 0.15


@pytest.mark.gpu
def test_the_device_samples_the_field_as_numpy_does() -> None:
    from stokes.fast.device import open_device
    from stokes.fast.sdf import sample_on_device

    spec = spec_for(_box(5.0), max_samples=6000)
    device, _info = open_device()
    try:
        gpu = sample_on_device(device, spec)
    finally:
        device.destroy()
    assert np.allclose(gpu, sample_numpy(spec), atol=1e-4)


@pytest.mark.gpu
def test_a_sampled_body_classifies_and_a_reacting_lattice_steps() -> None:
    """An imported cube's cells are the inside of the cube; a reacting lattice (the coupling
    buffer and the table bound) compiles and steps, and the scalar's step writes the coupling."""
    from stokes.fast.device import Lattice, open_device, params_bytes
    from stokes.fast.grid import grid_for
    from stokes.fast.lattice import scaling_for
    from stokes.fast.ports import pack_ports
    from stokes.fast.sdf import sample_on_device

    spec = spec_for(_box(6.0), max_samples=20_000)
    grid = grid_for((-0.006, -0.006, -0.006), (0.006, 0.006, 0.006), fidelity=2)
    device, _info = open_device()
    lattice = Lattice(device, grid)
    try:
        samples = sample_on_device(device, spec)
        table, masks = pack_ports([], 1.0, {})
        masks = np.concatenate([masks, stack([samples])])
        text = field_text(spec, spec.count)
        react = from_reply(_reply(), "f", "o", "d").gpu_table(0.0)
        lattice.load(text, table, masks, zones=[(text, False)], thermal=True, reacting=react)
        scaling = scaling_for(grid.dx, 0.01, 1e-5)
        lattice.classify(params_bytes(grid, scaling, 1, 0, init=True, thermal=True, react=True))
        fluid = (lattice.read_flags() & 0xFF) == 0
        ids = np.arange(grid.cells)
        i, j, k = ids % grid.nx, (ids // grid.nx) % grid.ny, ids // (grid.nx * grid.ny)
        centres = (
            np.stack([grid.origin[a] + ([i, j, k][a] + 0.5) * grid.dx for a in range(3)], -1) * 1e3
        )  # mm
        phi = np.max(np.abs(centres) - 6.0, axis=1)
        rim = (i == 0) | (j == 0) | (k == 0) | (i == grid.nx - 1) | (j == grid.ny - 1)
        rim |= k == grid.nz - 1
        # Sharp corners round by about half a sample (the module docstring): away from them, exact.
        settled = np.abs(phi) > spec.spacing
        assert abs(int(fluid.sum()) - int(((phi < 0) & ~rim).sum())) < 20
        assert np.array_equal(fluid[settled], ((phi < 0) & ~rim)[settled])
        lattice.set_params(params_bytes(grid, scaling, 1, 0, thermal=True, react=True))
        lattice.step(20)
        coupling = lattice.read_react()
        assert np.isfinite(coupling).all()
        assert np.allclose(coupling[fluid, 1], 1.0, atol=1e-5)  # Z = 0 everywhere: the air's
    finally:
        lattice.destroy()
        device.destroy()


def test_an_inlet_on_several_planes_is_written_face_by_face() -> None:
    """A ``normal`` inlet whose faces are not one plane gets each face's own inward normal in
    OpenFOAM (``surfaceNormalFixedValue``, negative ``refValue`` is inward); one with a varying
    speed is refused rather than written as one vector."""
    from stokes.compile.errors import CompileUnsupported
    from stokes.compile.foam import _render_dict
    from stokes.compile.of14.boundaries import velocity_field
    from stokes.compile.snapshot import PatchCondition
    from stokes.physics.conditions.profiles import TimeProfile

    slots = PatchCondition(
        "swirl_air", "patch", "velocity_inlet", velocity=(-2.0, 0.0, 0.0), normal_speed=2.0
    )
    text = _render_dict(velocity_field(slots), 0)
    assert "surfaceNormalFixedValue" in text and "uniform -2.0" in text
    flat = PatchCondition("inlet", "patch", "velocity_inlet", velocity=(-2.0, 0.0, 0.0))
    assert "fixedValue" in _render_dict(velocity_field(flat), 0)
    assert "surfaceNormal" not in _render_dict(velocity_field(flat), 0)
    varying = PatchCondition(
        "swirl_air",
        "patch",
        "velocity_inlet",
        velocity=(-2.0, 0.0, 0.0),
        normal_speed=2.0,
        velocity_profile=TimeProfile(form="sine", mean=2.0, amplitude=0.5, frequency=10.0),
    )
    with pytest.raises(CompileUnsupported):
        velocity_field(varying)


def test_a_flames_scalar_takes_steps_of_its_own_rather_than_slow_the_lattice() -> None:
    """``scaling_for(substep=True)``: a diffusivity past the scalar's explicit limit gives the
    scalar several steps a lattice step (up to ``SCALAR_STEPS_MAX``) at the asked-for lattice
    speed; without it the lattice speed is lowered, as for the temperature."""
    from stokes.fast.lattice import DIFFUSIVITY_LATTICE_MAX, SCALAR_STEPS_MAX, scaling_for

    dx, fastest, nu = 5e-5, 0.1, 1.5e-5
    fit = fastest * dx / 4e-4 * DIFFUSIVITY_LATTICE_MAX  # the speed the diffusivity allows
    slowed = scaling_for(dx, fastest, nu, speed=0.004, diffusivity=4e-4)
    stepped = scaling_for(dx, fastest, nu, speed=0.004, diffusivity=4e-4, substep=True)
    assert slowed.inlet_lattice_speed == pytest.approx(fit) and slowed.scalar_steps == 1
    assert stepped.inlet_lattice_speed == pytest.approx(0.004)
    assert stepped.scalar_steps == math.ceil(0.004 / fit)
    assert 4e-4 * stepped.dt / dx**2 / stepped.scalar_steps <= DIFFUSIVITY_LATTICE_MAX
    capped = scaling_for(dx, fastest, nu, speed=0.05, diffusivity=4e-4, substep=True)
    assert capped.scalar_steps == SCALAR_STEPS_MAX
    assert capped.inlet_lattice_speed == pytest.approx(fit * SCALAR_STEPS_MAX)
