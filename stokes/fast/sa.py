# ruff: noqa: E501 - the shader source is WGSL, one statement per line, as the GPU compiles it.
"""The Spalart-Allmaras eddy viscosity on the lattice's cells (ADR-0047 addendum 8).

The transported variable ``n`` (the model's ``nu~``) lives on the lattice's cells like the
temperature (``stokes.fast.wgsl.thermal_shader`` is the pattern): finite volumes, advection by the
cells' velocities (second order with van Leer's limiter, between cells of one fluid), diffusion
through the six faces, explicit in time on the lattice's clock, one step after each flow step.
The model's equations and constants are ``stokes.fast.lattice.SA_*``; ``sa_terms`` there is the
local arithmetic in numpy, ``saTerms`` here in WGSL.

**What is stored.** ``chi - SA_CHI_IN`` (``chi = n / nu``, a ratio, so a zone's own viscosity
needs no conversion): a buffer cleared to zero is the whole lattice at the inlet's value. The
eddy viscosity ``nu_t = n fv1``, in lattice units, is written to the ``mean`` buffer (the stress's
running mean of the shear-improved closure, unused here), where the flow's step reads it as an
addition to the relaxation time and the temperature's step as an eddy diffusivity.

**Boundaries.** A cell next to an inlet holds the inlet's ``chi``; next to an outlet it has no
gradient. At a wall, **with the wall model in force** (decision 37: every wall cell, one formula)
a cell with a wall link is not solved: its ``chi`` is ``kappa y+``, the log layer's
``n = kappa u_tau y``, with ``y+`` from the cell's speed and distance through Spalding's law (the
same ``u+`` the flow's step takes its wall viscosity from), so the flow's wall viscosity and the
model's eddy viscosity there agree in the log layer and ``fv1`` takes the eddy viscosity to
nothing in the sublayer; the cells beyond it are solved with those values as their neighbours.
This is the wall-function treatment of the model that Fluent's theory guide (section 4.2.7, read)
describes in words, a blend of the sublayer's and the log layer's values by ``y+``; here one
formula serves both and no ``y+`` is compared. **Without the wall model** the wall is a Dirichlet
face at ``n = 0`` half a cell away, the model's own condition for a resolved wall.

**Stability** (``SA_NU_MAX`` and ``SA_S_MAX``): ``n`` is held in ``[0, SA_NU_MAX]`` lattice units,
the destruction is implicit, the production's rate is capped, and ``S~`` has a floor.

The wall distance is the implicit field's ``|phi| / |grad phi|`` at each cell, computed once for a
classification (``distance_shader``).
"""

from __future__ import annotations

from stokes.fast import lattice as lat
from stokes.fast.kernel import _WALL
from stokes.fast.ports import PORT_STRIDE
from stokes.fast.wgsl import _CELL, PARAMS, _c, _f32, _offset, zone_fields

#: The port table's rows as ``zoneF`` and ``portF`` read them (no footprint masks here: the model
#: needs only which cells have a port and what kind).
_TABLE = f"""
const PS: u32 = {PORT_STRIDE}u;
fn portF(k: u32, i: u32) -> f32 {{ return ports[k * PS + i]; }}
fn zoneF(z: u32, i: u32) -> f32 {{ return ports[(P.zbase + z) * PS + i]; }}
"""

#: The model's functions and local sources in WGSL (``stokes.fast.lattice.sa_*`` in numpy).
_SA = f"""
const CB1: f32 = {_f32(lat.SA_CB1)};
const CB2: f32 = {_f32(lat.SA_CB2)};
const SIGMA: f32 = {_f32(lat.SA_SIGMA)};
const CV1: f32 = {_f32(lat.SA_CV1)};
const CW1: f32 = {_f32(lat.SA_CW1)};
const CW2: f32 = {_f32(lat.SA_CW2)};
const CW3_6: f32 = {_f32(lat.SA_CW3**6)};
const KAPPA: f32 = {_f32(lat.SA_KAPPA)};
const CHI_IN: f32 = {_f32(lat.SA_CHI_IN)};
const STILDA_MIN: f32 = {_f32(lat.SA_STILDA_MIN)};
const R_MAX: f32 = {_f32(lat.SA_R_MAX)};
const S_MAX: f32 = {_f32(lat.SA_S_MAX)};
const NU_MAX: f32 = {_f32(lat.SA_NU_MAX)};
fn saFv1(chi: f32) -> f32 {{ let c3 = chi * chi * chi; return c3 / (c3 + CV1 * CV1 * CV1); }}
fn saFv2(chi: f32) -> f32 {{ return 1.0 - chi / (1.0 + chi * saFv1(chi)); }}
fn saFw(r: f32) -> f32 {{
  let r2 = r * r;
  let g = r + CW2 * (r2 * r2 * r2 - r);
  let g2 = g * g;
  return g * pow((1.0 + CW3_6) / (g2 * g2 * g2 + CW3_6), 1.0 / 6.0);
}}
// (production, destruction rate) for n, nu, the vorticity and the wall distance d.
fn saTerms(n: f32, nu: f32, vort: f32, d: f32) -> vec2f {{
  let chi = n / nu;
  let k2d2 = KAPPA * KAPPA * d * d;
  var st = vort + n * saFv2(chi) / k2d2;
  st = min(max(max(st, STILDA_MIN * vort), 1e-20), S_MAX);
  let r = min(n / (st * k2d2), R_MAX);
  return vec2f(CB1 * st * n, CW1 * saFw(r) * n / (d * d));
}}
"""

#: The velocity difference across a cell along one axis, a neighbour that is not this fluid taken
#: as the wall half-way with the fluid at rest on it (as ``stokes.fast.kernel``'s ``diffOf``).
_DIFF = """
fn diffOf(id: u32, off: u32, code: u32, uc: vec3f) -> vec3f {
  var up = -uc; var um = -uc;
  if ((flags[id + off] & 0xffu) == code) { up = vel[id + off].xyz; }
  if ((flags[id - off] & 0xffu) == code) { um = vel[id - off].xyz; }
  return 0.5 * (up - um);
}
"""

#: van Leer's limited slope, as the temperature's step has it.
_LIMITER = "fn lim(a: f32, b: f32) -> f32 { if (a * b <= 0.0) { return 0.0; } return sign(a) * min(min(2.0 * abs(a), 2.0 * abs(b)), 0.5 * abs(a + b)); }"

#: The axis of each of the six axis directions, and whether it points the positive way.
_AXIS = {
    1: ("x", 1.0),
    2: ("x", -1.0),
    3: ("y", 1.0),
    4: ("y", -1.0),
    5: ("z", 1.0),
    6: ("z", -1.0),
}


def sa_shader(nx: int, ny: int) -> str:
    """One step of the eddy-viscosity variable, after a flow step: reads ``csrc`` (``chi`` less
    its inlet value), writes ``cdst`` and the eddy viscosity ``nut``."""
    lines = [
        PARAMS,
        "@group(0) @binding(0) var<storage, read> csrc: array<f32>;",
        "@group(0) @binding(1) var<storage, read_write> cdst: array<f32>;",
        "@group(0) @binding(2) var<storage, read> flags: array<u32>;",
        "@group(0) @binding(3) var<uniform> P: Params;",
        "@group(0) @binding(4) var<storage, read> ports: array<f32>;",
        "@group(0) @binding(5) var<storage, read> vel: array<vec4f>;",
        "@group(0) @binding(6) var<storage, read> dist: array<f32>;",
        "@group(0) @binding(7) var<storage, read_write> nut: array<f32>;",
        _CELL,
        _TABLE,
        f"const SPALDING_STEPS = {lat.SPALDING_STEPS};\nconst SPALDING_U_MAX = {_f32(lat.SPALDING_U_MAX)};",
        _WALL,
        _SA,
        _DIFF,
        _LIMITER,
        "@compute @workgroup_size(64) fn main(@builtin(workgroup_id) wg: vec3u, @builtin(local_invocation_index) li: u32) {",
        "  let id = cellId(wg, li); if (id >= P.n) { return; }",
        "  let code = flags[id] & 0xffu;",
        "  if (!isFluid(code)) { return; }",
        "  let zone = zoneOf(code);",
        "  let nul = max((1.0 / zoneF(zone, 0u) - 0.5) / 3.0, 1e-9);",
        "  let adj = (flags[id] >> 8u) & 0xffu;",
        "  let uc = vel[id].xyz;",
        "  let d = dist[id];",
        # The cells next to an inlet hold its value.
        "  if (adj > 0u && portF(adj - 1u, 3u) < 0.5) { cdst[id] = 0.0; nut[id] = nul * CHI_IN * saFv1(CHI_IN); return; }",
        "  var walled = false;",
    ]
    for d in range(1, 19):
        lines.append(
            f"  if ((flags[u32(i32(id) - ({_offset(d, nx, ny)}))] & 0xffu) != code) {{ walled = true; }}"
        )
    lines += [
        # A wall cell under the wall model: chi = kappa y+, not solved.
        "  if (P.wall == 1u && adj == 0u && walled) {",
        "    let rr = length(uc) * min(d, 4.0) / nul;",
        "    var chi = 0.0;",
        "    if (rr > 0.0) { chi = P.wall_kappa * rr / spaldingUplus(rr); }",
        "    chi = min(chi, NU_MAX / nul);",
        "    cdst[id] = chi - CHI_IN; nut[id] = nul * chi * saFv1(chi);",
        "    return;",
        "  }",
        "  let nc = (csrc[id] + CHI_IN) * nul;",
        "  let dv0 = diffOf(id, 1u, code, uc); let dv1 = diffOf(id, P.nx, code, uc); let dv2 = diffOf(id, P.nx * P.ny, code, uc);",
        "  let vort = length(vec3f(dv1.z - dv2.y, dv2.x - dv0.z, dv0.y - dv1.x));",
        "  var diff = 0.0; var adv = 0.0;",
        "  var gr = vec3f(0.0);",
        "  let resolved = P.wall == 0u && adj == 0u;",
    ]
    for d in range(1, 7):
        off = _offset(d, nx, ny)
        comp, sign = _AXIS[d]
        half = _f32(0.5 * sign)
        lines += [
            f"  {{ let s = u32(i32(id) + ({off})); let cn = flags[s] & 0xffu;",
            "    if (cn == code) {",
            "      let nn = (csrc[s] + CHI_IN) * nul;",
            "      diff += (nul + 0.5 * (nc + nn)) / SIGMA * (nn - nc);",
            f"      gr.{comp} += {half} * nn;",
            f"      let uf = 0.5 * dot({_c(d)}, uc + vel[s].xyz);",
            "      var tf = nc;",
            "      if (uf > 0.0) {",
            f"        let b = u32(i32(id) - ({off})); var tu = nc; if ((flags[b] & 0xffu) == code) {{ tu = (csrc[b] + CHI_IN) * nul; }}",
            "        tf = nc + 0.5 * lim(nc - tu, nn - nc);",
            "      } else {",
            f"        let b = u32(i32(s) + ({off})); var tu = nn; if ((flags[b] & 0xffu) == code) {{ tu = (csrc[b] + CHI_IN) * nul; }}",
            "        tf = nn + 0.5 * lim(nn - tu, nc - nn);",
            "      }",
            "      adv += uf * (tf - nc);",
            "    } else if (resolved) {",
            # A resolved wall: n = 0 on the face half a cell away.
            "      diff += 2.0 * (nul + 0.5 * nc) / SIGMA * (0.0 - nc);",
            f"      gr.{comp} += {half} * (-nc);",
            "    } else {",
            f"      gr.{comp} += {half} * nc;",
            "    }",
            "  }",
        ]
    lines += [
        "  let pd = saTerms(nc, nul, vort, d);",
        "  let rest = nc - adv + pd.x + diff + CB2 / SIGMA * dot(gr, gr);",
        "  let nn = clamp(rest / (1.0 + pd.y), 0.0, NU_MAX);",
        "  let chi = nn / nul;",
        "  cdst[id] = chi - CHI_IN; nut[id] = nn * saFv1(chi);",
        "}",
    ]
    return "\n".join(lines)


def distance_shader(fields: list[tuple[str, bool]]) -> str:
    """Each fluid cell's wall distance in cells, ``|phi| / |grad phi|`` from the implicit field
    (the gradient by central differences over one cell, its length held at least 1, see the
    comment in the shader) and the distance at least ``SA_DISTANCE_MIN``. Measured against the exact distance on a pipe
    and a square duct in ``tests/test_fast_sa_gpu.py``."""
    lines = [
        PARAMS,
        "@group(0) @binding(0) var<storage, read> flags: array<u32>;",
        "@group(0) @binding(1) var<uniform> P: Params;",
        "@group(0) @binding(2) var<storage, read_write> dist: array<f32>;",
        # The masks' buffer, which an imported body's sampled field reads (``stokes.fast.sdf``).
        "@group(0) @binding(3) var<storage, read> masks: array<u32>;",
        _CELL,
        zone_fields(fields),
        "@compute @workgroup_size(64) fn main(@builtin(workgroup_id) wg: vec3u, @builtin(local_invocation_index) li: u32) {",
        "  let id = cellId(wg, li); if (id >= P.n) { return; }",
        "  let code = flags[id] & 0xffu;",
        "  _ = masks[0];",
        "  if (!isFluid(code)) { dist[id] = 1.0; return; }",
        "  let i = id % P.nx; let j = (id / P.nx) % P.ny; let k = id / (P.nx * P.ny);",
        "  let pos = posOf(i, j, k);",
        "  let hh = 0.5 * P.dx;",
        "  let p0 = phiOf(code, pos);",
        "  let gv = vec3f(phiOf(code, pos + vec3f(hh, 0.0, 0.0)) - phiOf(code, pos - vec3f(hh, 0.0, 0.0)), phiOf(code, pos + vec3f(0.0, hh, 0.0)) - phiOf(code, pos - vec3f(0.0, hh, 0.0)), phiOf(code, pos + vec3f(0.0, 0.0, hh)) - phiOf(code, pos - vec3f(0.0, 0.0, hh))) / P.dx;",
        # The gradient's length is held at least 1: the fields the implicit builders make are
        # distances (|grad phi| = 1) or bound by one, and across a crease (the diagonal of a square
        # duct) or on a pipe's axis the central difference reads less (0.71 and 0), which made the
        # distance 1.41 times too large there. Where a field varies more slowly than a distance
        # (a lattice's sheet) this gives |phi|, which is a lower bound of the distance.
        f"  dist[id] = max(-p0 / max(length(gv), 1.0) / P.dx, {_f32(lat.SA_DISTANCE_MIN)});",
        "}",
    ]
    return "\n".join(lines)
