# ruff: noqa: E501 - the shader source is WGSL, one statement per line, as the GPU compiles it.
"""Imported bodies in Fast mode: a signed distance field sampled from the body's triangles
(ADR-0047 addendum 11).

An implicit part's field is a function the shaders call (``stokes.fast.wgsl.compile_field``). An
imported part (STEP, IGES, STL) has only its display mesh, so its field is **sampled once on a
regular grid** and the shaders read it back by trilinear interpolation. The samples travel at the
end of the port masks' buffer, which every shader that calls a field already binds, so an imported
body needs no binding of its own: ``compile_field`` reads a zone's text ``sdf ...`` (written by
``field_text``) and emits a ``phi`` that reads ``masks`` from ``arrayLength(&masks) - tail``.

**The samples are computed on the device** (``sample_on_device``): each sample takes the smallest
distance to every triangle and the generalised winding number (the triangles' solid angles summed,
Jacobson et al. 2013), inside where the winding number's size passes one half, so a tessellation
with small gaps or either orientation still has an inside. Brute force, in chunks small enough that
no one dispatch nears the driver's watchdog; a few seconds for millions of samples on a discrete
GPU. ``sample_numpy`` is the same arithmetic for the tests.

**Sharp edges are rounded by about half a sample.** The grid spacing is chosen so the samples fit
``MAX_SAMPLES`` (``spacing``): 0.75 mm for a body 130 x 130 x 200 mm.
"""

from __future__ import annotations

import hashlib
import math
import struct
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from numpy.typing import NDArray

from stokes.fast.errors import FastInvalid

#: The most samples one body's field takes: 32 MB of f32.
MAX_SAMPLES = 8_000_000
#: Samples beyond the body's bounding box on every side.
MARGIN = 3
#: The most triangles a body may have: the brute-force distance is linear in them.
MAX_TRIANGLES = 400_000
#: Sample-triangle pairs per dispatch, well inside a driver's watchdog.
PAIRS_PER_DISPATCH = 1_500_000_000
GROUP = 64


@dataclass(frozen=True)
class SdfSpec:
    """One imported body's sampled field: where its grid is and what it is sampled from."""

    origin: tuple[float, float, float]
    """The first sample's position, mm."""
    spacing: float
    """Between samples, mm."""
    dims: tuple[int, int, int]
    triangles: NDArray[np.float32] = field(compare=False, repr=False)
    """``(n, 3, 3)``, mm."""
    digest: str = ""

    @property
    def count(self) -> int:
        return self.dims[0] * self.dims[1] * self.dims[2]


def spec_for(triangles_mm: NDArray[np.floating[Any]], max_samples: int = MAX_SAMPLES) -> SdfSpec:
    """The grid for a body's triangles (mm): a cubic spacing that fits ``max_samples`` with
    ``MARGIN`` samples round the bounding box."""
    tris = np.ascontiguousarray(triangles_mm, dtype=np.float32).reshape(-1, 3, 3)
    if tris.shape[0] == 0:
        raise FastInvalid("the imported body has no surface triangles")
    if tris.shape[0] > MAX_TRIANGLES:
        raise FastInvalid(
            f"the imported body has {tris.shape[0]} triangles; Fast mode samples at most "
            f"{MAX_TRIANGLES}",
            details={"triangles": int(tris.shape[0]), "max": MAX_TRIANGLES},
        )
    low = tris.reshape(-1, 3).min(axis=0).astype(np.float64)
    high = tris.reshape(-1, 3).max(axis=0).astype(np.float64)
    extent = np.maximum(high - low, 1e-6)
    h = float(np.cbrt(np.prod(extent) / max_samples))
    for _ in range(50):
        dims = np.ceil(extent / h).astype(int) + 1 + 2 * MARGIN
        if int(np.prod(dims)) <= max_samples:
            break
        h *= 1.03
    origin = low - MARGIN * h
    digest = hashlib.sha256(tris.tobytes()).hexdigest()[:16]
    return SdfSpec(
        origin=(float(origin[0]), float(origin[1]), float(origin[2])),
        spacing=h,
        dims=(int(dims[0]), int(dims[1]), int(dims[2])),
        triangles=tris,
        digest=digest,
    )


def field_text(spec: SdfSpec, tail: int) -> str:
    """The zone's field text: ``compile_field`` reads it as a sampled field whose first sample is
    ``tail`` words before the end of the masks' buffer."""
    nx, ny, nz = spec.dims
    ox, oy, oz = spec.origin
    return f"sdf {tail} {nx} {ny} {nz} {ox!r} {oy!r} {oz!r} {spec.spacing!r} {spec.digest}\n"


def compile_sampled(line: str, f32: Any) -> str:  # Any: wgsl._f32
    """The WGSL ``phi`` of a ``sdf`` field text line (``field_text``)."""
    parts = line.split()
    if len(parts) != 10 or parts[0] != "sdf":
        raise FastInvalid("a sampled field's line is malformed", details={"line": line[:80]})
    try:
        tail, nx, ny, nz = (int(v) for v in parts[1:5])
        ox, oy, oz, h = (float(v) for v in parts[5:9])
    except ValueError:
        raise FastInvalid("a sampled field's line is malformed") from None
    if (
        min(nx, ny, nz) < 2
        or tail < nx * ny * nz
        or not all(map(math.isfinite, (ox, oy, oz, h)))
        or h <= 0
    ):
        raise FastInvalid("a sampled field's grid is not valid")
    return "\n".join(
        [
            "fn phi(p: vec3f) -> f32 {",
            f"  let g = (p - vec3f({f32(ox)}, {f32(oy)}, {f32(oz)})) / {f32(h)};",
            f"  let top = vec3f({float(nx - 1)}, {float(ny - 1)}, {float(nz - 1)});",
            "  let gc = clamp(g, vec3f(0.0), top);",
            f"  let outside = length(g - gc) * {f32(h)};",
            "  let c = min(floor(gc), top - vec3f(1.0));",
            "  let t = gc - c;",
            "  let i = u32(c.x); let j = u32(c.y); let k = u32(c.z);",
            f"  let base = arrayLength(&masks) - {tail}u;",
            f"  let a = base + i + {nx}u * (j + {ny}u * k);",
            f"  let sx = 1u; let sy = {nx}u; let sz = {nx * ny}u;",
            "  let v000 = bitcast<f32>(masks[a]); let v100 = bitcast<f32>(masks[a + sx]);",
            "  let v010 = bitcast<f32>(masks[a + sy]); let v110 = bitcast<f32>(masks[a + sx + sy]);",
            "  let v001 = bitcast<f32>(masks[a + sz]); let v101 = bitcast<f32>(masks[a + sx + sz]);",
            "  let v011 = bitcast<f32>(masks[a + sy + sz]); let v111 = bitcast<f32>(masks[a + sx + sy + sz]);",
            "  let x00 = mix(v000, v100, t.x); let x10 = mix(v010, v110, t.x);",
            "  let x01 = mix(v001, v101, t.x); let x11 = mix(v011, v111, t.x);",
            "  let v = mix(mix(x00, x10, t.y), mix(x01, x11, t.y), t.z);",
            "  return v + outside;",
            "}",
            "",
        ]
    )


# ---------------------------------------------------------------------------- sampling


_KERNEL = """
struct S { nx: u32, ny: u32, nz: u32, ntri: u32, ox: f32, oy: f32, oz: f32, h: f32, first: u32, count: u32, pad0: u32, pad1: u32 };
@group(0) @binding(0) var<storage, read> tri: array<f32>;
@group(0) @binding(1) var<storage, read_write> out: array<f32>;
@group(0) @binding(2) var<uniform> s: S;

fn closest(p: vec3f, a: vec3f, b: vec3f, c: vec3f) -> vec3f {
  let ab = b - a; let ac = c - a; let ap = p - a;
  let d1 = dot(ab, ap); let d2 = dot(ac, ap);
  if (d1 <= 0.0 && d2 <= 0.0) { return a; }
  let bp = p - b; let d3 = dot(ab, bp); let d4 = dot(ac, bp);
  if (d3 >= 0.0 && d4 <= d3) { return b; }
  let vc = d1 * d4 - d3 * d2;
  if (vc <= 0.0 && d1 >= 0.0 && d3 <= 0.0) { return a + ab * (d1 / (d1 - d3)); }
  let cp = p - c; let d5 = dot(ab, cp); let d6 = dot(ac, cp);
  if (d6 >= 0.0 && d5 <= d6) { return c; }
  let vb = d5 * d2 - d1 * d6;
  if (vb <= 0.0 && d2 >= 0.0 && d6 <= 0.0) { return a + ac * (d2 / (d2 - d6)); }
  let va = d3 * d6 - d5 * d4;
  if (va <= 0.0 && (d4 - d3) >= 0.0 && (d5 - d6) >= 0.0) { return b + (c - b) * ((d4 - d3) / ((d4 - d3) + (d5 - d6))); }
  let den = 1.0 / (va + vb + vc);
  return a + ab * (vb * den) + ac * (vc * den);
}

@compute @workgroup_size(64) fn main(@builtin(global_invocation_id) gid: vec3u, @builtin(num_workgroups) nw: vec3u) {
  let local = gid.x + gid.y * nw.x * 64u;
  if (local >= s.count) { return; }
  let id = s.first + local;
  let i = id % s.nx; let j = (id / s.nx) % s.ny; let k = id / (s.nx * s.ny);
  let p = vec3f(s.ox, s.oy, s.oz) + vec3f(f32(i), f32(j), f32(k)) * s.h;
  var best = 3.4e38; var wind = 0.0;
  for (var t = 0u; t < s.ntri; t = t + 1u) {
    let o = 9u * t;
    let a = vec3f(tri[o], tri[o + 1u], tri[o + 2u]);
    let b = vec3f(tri[o + 3u], tri[o + 4u], tri[o + 5u]);
    let c = vec3f(tri[o + 6u], tri[o + 7u], tri[o + 8u]);
    let q = closest(p, a, b, c) - p;
    best = min(best, dot(q, q));
    let ra = a - p; let rb = b - p; let rc = c - p;
    let la = length(ra); let lb = length(rb); let lc = length(rc);
    let num = dot(ra, cross(rb, rc));
    let den = la * lb * lc + dot(ra, rb) * lc + dot(ra, rc) * lb + dot(rb, rc) * la;
    wind += atan2(num, den);
  }
  // The solid angle is twice the atan2: the winding number is the sum over 4 pi.
  var d = sqrt(best);
  if (abs(wind) / 6.2831853 > 0.5) { d = -d; }
  out[id] = d;
}
"""


def sample_on_device(device: Any, spec: SdfSpec) -> NDArray[np.float32]:  # Any: wgpu device
    """Every sample of the body's field (mm, negative inside), in x-fastest order."""
    import wgpu

    # Imported here: stokes.fast.device loads every shader module, which this module need not.
    from stokes.fast.device import read_buffer

    tris = np.ascontiguousarray(spec.triangles, dtype=np.float32).reshape(-1)
    ntri = tris.size // 9
    count = spec.count
    usage = wgpu.BufferUsage
    tri_buffer = device.create_buffer_with_data(data=tris, usage=usage.STORAGE)
    out = device.create_buffer(size=count * 4, usage=usage.STORAGE | usage.COPY_SRC)
    uniform = device.create_buffer(size=48, usage=usage.UNIFORM | usage.COPY_DST | usage.COPY_SRC)
    pipeline = device.create_compute_pipeline(
        layout="auto",
        compute={"module": device.create_shader_module(code=_KERNEL), "entry_point": "main"},
    )
    group = device.create_bind_group(
        layout=pipeline.get_bind_group_layout(0),
        entries=[
            {
                "binding": 0,
                "resource": {"buffer": tri_buffer, "offset": 0, "size": tri_buffer.size},
            },
            {"binding": 1, "resource": {"buffer": out, "offset": 0, "size": out.size}},
            {"binding": 2, "resource": {"buffer": uniform, "offset": 0, "size": 48}},
        ],
    )
    per = max(GROUP, (PAIRS_PER_DISPATCH // max(ntri, 1)) // GROUP * GROUP)
    nx, ny, nz = spec.dims
    ox, oy, oz = spec.origin
    first = 0
    try:
        while first < count:
            n = min(per, count - first)
            device.queue.write_buffer(
                uniform,
                0,
                struct.pack("<4I4f4I", nx, ny, nz, ntri, ox, oy, oz, spec.spacing, first, n, 0, 0),
            )
            groups = (n + GROUP - 1) // GROUP
            gx = min(groups, 65535)
            gy = (groups + gx - 1) // gx
            encoder = device.create_command_encoder()
            compute = encoder.begin_compute_pass()
            compute.set_pipeline(pipeline)
            compute.set_bind_group(0, group)
            compute.dispatch_workgroups(gx, gy, 1)
            compute.end()
            device.queue.submit([encoder.finish()])
            # Wait for this chunk before queueing the next: each stays well inside the watchdog.
            read_buffer(device, uniform, 0, 4)
            first += n
        return np.frombuffer(read_buffer(device, out), dtype=np.float32).copy()
    finally:
        for buffer in (tri_buffer, out, uniform):
            buffer.destroy()


def sample_numpy(spec: SdfSpec) -> NDArray[np.float32]:
    """``sample_on_device`` in numpy, for small grids in the tests."""
    nx, ny, nz = spec.dims
    k, j, i = np.meshgrid(np.arange(nz), np.arange(ny), np.arange(nx), indexing="ij")
    points = np.stack([i.ravel(), j.ravel(), k.ravel()], axis=1) * spec.spacing + np.asarray(
        spec.origin
    )
    tris = spec.triangles.astype(np.float64).reshape(-1, 3, 3)
    best = np.full(points.shape[0], np.inf)
    wind = np.zeros(points.shape[0])
    for a, b, c in tris:
        best = np.minimum(best, _distance2(points, a, b, c))
        ra, rb, rc = a - points, b - points, c - points
        la, lb, lc = (np.linalg.norm(r, axis=1) for r in (ra, rb, rc))
        num = np.einsum("ij,ij->i", ra, np.cross(rb, rc))
        den = (
            la * lb * lc
            + np.einsum("ij,ij->i", ra, rb) * lc
            + np.einsum("ij,ij->i", ra, rc) * lb
            + np.einsum("ij,ij->i", rb, rc) * la
        )
        wind += np.arctan2(num, den)
    d = np.sqrt(best)
    d[np.abs(wind) / (2 * np.pi) > 0.5] *= -1.0
    return d.astype(np.float32)


def _distance2(
    p: NDArray[np.float64], a: Any, b: Any, c: Any
) -> NDArray[np.float64]:  # Any: 3-vectors
    """Squared distance from each point to the triangle ``abc`` (by projection and the edges)."""
    ab, ac = b - a, c - a
    n = np.cross(ab, ac)
    nn = float(n @ n)
    best = np.full(p.shape[0], np.inf)
    for s, e in ((a, b), (b, c), (c, a)):
        d = e - s
        t = np.clip(((p - s) @ d) / max(float(d @ d), 1e-30), 0.0, 1.0)
        q = s + t[:, None] * d - p
        best = np.minimum(best, np.einsum("ij,ij->i", q, q))
    if nn > 1e-30:
        ap = p - a
        dist = (ap @ n) / math.sqrt(nn)
        proj = p - dist[:, None] * (n / math.sqrt(nn))
        # barycentric inside test
        v0, v1, v2 = ab, ac, proj - a
        d00, d01, d11 = v0 @ v0, v0 @ v1, v1 @ v1
        d20, d21 = v2 @ v0, v2 @ v1
        den = d00 * d11 - d01 * d01
        v = (d11 * d20 - d01 * d21) / den
        w = (d00 * d21 - d01 * d20) / den
        inside = (v >= 0) & (w >= 0) & (v + w <= 1)
        best = np.where(inside, np.minimum(best, dist * dist), best)
    return best


def stack(specs_and_samples: list[NDArray[np.float32]]) -> NDArray[np.uint32]:
    """The samples of every imported body, in zone order, as the words the masks end with."""
    if not specs_and_samples:
        return np.zeros(0, dtype=np.uint32)
    return np.concatenate([s.astype(np.float32).view(np.uint32) for s in specs_and_samples])
