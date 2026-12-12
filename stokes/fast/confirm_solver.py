"""Fast mode's Confirm solve: steady, laminar, conjugate flow on the lattice's own cells (ADR-0050).

Run as its own process by ``stokes.fast.confirm`` (``python confirm_solver.py <in.npz> <out.npz>
<gpu|cpu>``): it imports NumPy and SciPy, and CuPy with nvmath-python (cuDSS) only for ``gpu``,
which are the user's own install and never a Stokes dependency (``docs/engineering/
dependencies.md``). It reads arrays only (``allow_pickle=False``), writes one JSON line per step on
stdout and its result to ``<out.npz>`` and ``<out.npz>.json``.

Ported from the owner's earlier unit-cell solver (``cell_gpu.py``, the owner's own code, ported
2026-12-04 with the owner's confirmation), with its geometry and names left out and the solver
generalised: ports on any face of any cell, several fluids that never mix, solids, thermal walls and
a 2D case's one-cell depth.

Grid    the lattice's cells, C order over (nx, ny, nz); widths ``h[axis]`` per cell. Every cell is
        void (0), fluid (1) or solid (2), with its zone; ``flow_on`` marks the fluid cells joined to
        a port (a pocket that is not stays still and only conducts).
Faces   between two flowing cells of one zone; an inlet face carries a given normal speed and
        temperature, an outlet face a given pressure. Every other face of a flowing cell is a
        no-slip wall; along a 2D case's ``flat`` axis there are no faces and no shear.
Flow    staggered (MAC) finite volume: pressure at cell centres, normal velocity on faces,
        first-order upwind convection, Picard iteration; each step one linear system for every
        velocity and pressure together.
Energy  one linear system for every fluid and solid cell: harmonic conductance between cells,
        upwind convection with the converged face fluxes, wall temperatures and heat fluxes.
Solver  a sparse LU: cuDSS on the GPU (nvmath-python), the factorisation planned once per grid and
        reused as an approximate inverse once the flow changes little; or SciPy's SuperLU on the
        CPU.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np

#: numpy or CuPy array: the same assembly runs on either.
Array = Any

FLUID, SOLID = 1, 2
INLET, OUTLET, WALL_T, WALL_Q = 1, 2, 3, 4
#: CPU threads for cuDSS's reordering (done once per grid).
HOST_THREADS = 8


# ------------------------------------------------------------------ the grid and its faces


class Grid:
    """The cells, their neighbours and their widths."""

    def __init__(
        self,
        shape: tuple[int, int, int],
        widths: list[np.ndarray],
        kind: np.ndarray,
        zone: np.ndarray,
        flow_on: np.ndarray,
        flat: int = -1,
    ) -> None:
        nx, ny, nz = self.n = shape
        self.N = nx * ny * nz
        self.flat = flat
        self.kf = np.asarray(kind, np.int8).ravel()
        self.zone = np.asarray(zone, np.int64).ravel()
        self.flow = np.asarray(flow_on, bool).ravel() & (self.kf == FLUID)
        i, j, k = (a.ravel() for a in np.meshgrid(*(np.arange(c) for c in shape), indexing="ij"))
        self.ijk = (i, j, k)
        size = (nx, ny, nz)
        nb = np.full((6, self.N), -1, np.int64)
        for axis, index in enumerate((i, j, k)):
            if axis == flat:
                continue
            step = (ny * nz, nz, 1)[axis]
            up = index < size[axis] - 1
            nb[2 * axis, up] = np.flatnonzero(up) + step
            down = index > 0
            nb[2 * axis + 1, down] = np.flatnonzero(down) - step
        active = self.kf > 0
        nb[:, ~active] = -1
        hit = nb >= 0
        nb[hit] = np.where(active[nb[hit]], nb[hit], -1)
        self.nb = nb
        """Neighbours that conduct: any two cells that are not void."""
        linked = nb >= 0
        src = np.broadcast_to(np.arange(self.N), nb.shape)[linked]
        dst = nb[linked]
        same = self.flow[src] & self.flow[dst] & (self.zone[src] == self.zone[dst])
        self.nbf = np.full_like(nb, -1)
        self.nbf[linked] = np.where(same, dst, -1)
        """Neighbours the flow crosses: two flowing cells of one zone."""
        self.h = [np.asarray(widths[a], float)[(i, j, k)[a]] for a in range(3)]
        self.area = [self.h[1] * self.h[2], self.h[0] * self.h[2], self.h[0] * self.h[1]]
        self.volume = self.h[0] * self.h[1] * self.h[2]


class Faces:
    """The flow's faces: internal (``kind`` 0), inlet (1) and outlet (2). A face's velocity is
    positive along its axis; ``L`` is the cell on its low side and ``R`` on its high side (-1 for
    a boundary face on that side), ``C`` the cell that owns a boundary face."""

    def __init__(
        self, g: Grid, bcell: np.ndarray, bdir: np.ndarray, bkind: np.ndarray, bval: np.ndarray
    ) -> None:
        Ls, Rs, axes, kinds, owner, u0, pout = [], [], [], [], [], [], []
        for a in range(3):
            c = np.flatnonzero(g.nbf[2 * a] >= 0)
            Ls.append(c)
            Rs.append(g.nbf[2 * a, c])
            axes.append(np.full(c.size, a))
            kinds.append(np.zeros(c.size, np.int8))
            owner.append(np.full(c.size, -1))
            u0.append(np.zeros(c.size))
            pout.append(np.zeros(c.size))
        port = (bkind == INLET) | (bkind == OUTLET)
        c, d, kd, val = bcell[port], bdir[port], bkind[port], bval[port]
        keep = g.flow[c]
        c, d, kd, val = c[keep], d[keep], kd[keep], val[keep]
        a = d // 2
        high = d % 2 == 0
        Ls.append(np.where(high, c, -1))
        Rs.append(np.where(high, -1, c))
        axes.append(a)
        kinds.append(kd.astype(np.int8))
        owner.append(c)
        # An inlet's speed is into the fluid: on a cell's high face that is along -axis.
        u0.append(np.where(kd == INLET, np.where(high, -val, val), 0.0))
        pout.append(np.where(kd == OUTLET, val, 0.0))
        self.L, self.R = np.concatenate(Ls), np.concatenate(Rs)
        self.ax, self.kind = np.concatenate(axes), np.concatenate(kinds)
        self.C = np.concatenate(owner)
        self.u0, self.pout = np.concatenate(u0), np.concatenate(pout)
        self.nf = self.L.size
        self.cell = np.where(self.C >= 0, self.C, self.L)
        """A cell of every face: the owner of a boundary face, the low cell of an internal one."""
        self.high = (self.kind > 0) & (self.R < 0)
        """A boundary face on its owner's high side."""
        self.up = np.full((3, g.N), -1, np.int64)
        self.dn = np.full((3, g.N), -1, np.int64)
        fi = np.arange(self.nf)
        for axis in range(3):
            m = self.ax == axis
            low_cell = m & (self.L >= 0)
            self.up[axis, self.L[low_cell]] = fi[low_cell]
            high_cell = m & (self.R >= 0)
            self.dn[axis, self.R[high_cell]] = fi[high_cell]


# ------------------------------------------------------------------ sparse LU


class CpuLU:
    """SciPy's SuperLU; a fixed pattern given as (rows, cols), values summed."""

    def __init__(self, rows: np.ndarray, cols: np.ndarray, n: int) -> None:
        self.rows, self.cols, self.n = rows, cols, n
        self.timing = {"plan_s": 0.0, "factor_s": 0.0, "solve_s": 0.0, "n_factor": 0}
        self.last_residual = 1.0
        self.A: Any = None  # Any: scipy.sparse.csr_matrix
        self._lu: Any = None  # Any: scipy SuperLU

    def matrix(self, vals: np.ndarray) -> Any:  # Any: scipy.sparse.csr_matrix
        from scipy.sparse import coo_matrix

        return coo_matrix((vals, (self.rows, self.cols)), shape=(self.n, self.n)).tocsr()

    def factor(self, vals: np.ndarray) -> None:
        from scipy.sparse.linalg import splu

        t0 = time.perf_counter()
        self.A = self.matrix(vals)
        self._lu = splu(self.A.tocsc(), permc_spec="COLAMD")
        self.timing["factor_s"] += time.perf_counter() - t0
        self.timing["n_factor"] += 1

    def solve(
        self, b: np.ndarray, A: Any = None, refine: int = 6, tol: float = 1e-10
    ) -> np.ndarray:  # Any: csr
        t0 = time.perf_counter()
        A = self.A if A is None else A
        x = self._lu.solve(b)
        nb = float(np.linalg.norm(b)) or 1.0
        res = float(np.linalg.norm(b - A @ x)) / nb
        for _ in range(refine):
            if res < tol:
                break
            x = x + self._lu.solve(b - A @ x)
            res = float(np.linalg.norm(b - A @ x)) / nb
        self.timing["solve_s"] += time.perf_counter() - t0
        self.last_residual = res
        return np.asarray(x)

    def free(self) -> None:
        self._lu = None


class GpuLU:
    """cuDSS through nvmath-python. Factors in float32 (fast on workstation GPUs), refined in
    float64; equilibrated by rows then columns."""

    def __init__(self, rows: Array, cols: Array, n: int, dtype: str = "float32") -> None:
        import cupy as cp

        self.xp, self.n, self.dtype = cp, n, dtype
        key = rows.astype(cp.int64) * n + cols.astype(cp.int64)
        uniq, inv = cp.unique(key, return_inverse=True)
        self.inv = inv.ravel()
        self.nnz = int(uniq.size)
        self.row_of = (uniq // n).astype(cp.int32)
        self.indices = (uniq % n).astype(cp.int32)
        self.indptr = cp.searchsorted(self.row_of, cp.arange(n + 1, dtype=cp.int32)).astype(
            cp.int32
        )
        self.solver: Any = None  # Any: nvmath DirectSolver
        self.timing = {"plan_s": 0.0, "factor_s": 0.0, "solve_s": 0.0, "n_factor": 0}
        self.last_residual = 1.0

    def matrix(self, vals: Array) -> Any:  # Any: cupyx csr_matrix
        import cupyx.scipy.sparse as csp

        data = self.xp.bincount(self.inv, weights=vals, minlength=self.nnz)
        return csp.csr_matrix((data, self.indices, self.indptr), shape=(self.n, self.n))

    def factor(self, vals: Array) -> None:
        import cupyx.scipy.sparse as csp
        import nvmath

        xp = self.xp
        A = self.matrix(vals)
        r = 1.0 / xp.maximum(_rowmax(abs(A.data), self.row_of, self.n), 1e-300)
        data = A.data * r[self.row_of]
        c = 1.0 / xp.maximum(_rowmax(abs(data), self.indices, self.n), 1e-300)
        data = data * c[self.indices]
        self.A, self.r, self.c = A, r, c
        M = nvmath.sparse.advanced
        t0 = time.perf_counter()
        if self.solver is None:
            # nvmath keeps references to these buffers: later values are written into them in place.
            self.As = csp.csr_matrix(
                (data.astype(self.dtype), self.indices, self.indptr), shape=(self.n, self.n)
            )
            self.bbuf = xp.zeros(self.n, dtype=self.dtype)
            layer = _mtlayer()
            self.solver = M.DirectSolver(
                self.As,
                self.bbuf,
                options=M.DirectSolverOptions(blocking=True, multithreading_lib=layer),
            )
            self.solver.plan_config.matching_algorithm = M.DirectSolverMatchingAlg.AUTO
            if layer:
                self.solver.plan_config.host_nthreads = HOST_THREADS
            self.solver.solution_config.ir_num_steps = 2
            self.solver.plan()
            xp.cuda.Stream.null.synchronize()
            self.timing["plan_s"] += time.perf_counter() - t0
            t0 = time.perf_counter()
        else:
            self.As.data[...] = data.astype(self.dtype)
        self.solver.factorize()
        xp.cuda.Stream.null.synchronize()
        self.timing["factor_s"] += time.perf_counter() - t0
        self.timing["n_factor"] += 1

    def _apply(self, rhs: Array) -> Array:
        self.bbuf[...] = (self.r * rhs).astype(self.dtype)
        return self.c * self.solver.solve().astype(self.xp.float64)

    def solve(
        self, b: Array, A: Any = None, refine: int = 6, tol: float = 1e-10
    ) -> Array:  # Any: csr
        xp = self.xp
        t0 = time.perf_counter()
        A = self.A if A is None else A
        x = self._apply(b)
        nb = float(xp.linalg.norm(b)) or 1.0
        res = float(xp.linalg.norm(b - A @ x)) / nb
        for _ in range(refine):
            if res < tol:
                break
            x = x + self._apply(b - A @ x)
            res = float(xp.linalg.norm(b - A @ x)) / nb
        xp.cuda.Stream.null.synchronize()
        self.timing["solve_s"] += time.perf_counter() - t0
        self.last_residual = res
        return x

    def free(self) -> None:
        if self.solver is not None:
            self.solver.free()
            self.solver = None


def _mtlayer() -> str | None:
    """cuDSS's OpenMP threading layer from the nvidia-cudss wheel, if present."""
    try:
        import glob

        import nvidia

        for p in nvidia.__path__:
            hits = glob.glob(os.path.join(p, "cu*", "bin", "cudss_mtlayer*.dll")) + glob.glob(  # noqa: PTH118, PTH207
                os.path.join(p, "cu*", "lib", "libcudss_mtlayer*.so*")  # noqa: PTH118
            )
            if hits:
                return str(hits[0])
    except ImportError:
        return None
    return None


def _rowmax(vals: Array, idx: Array, n: int) -> Array:
    import cupy as cp
    import cupyx

    out = cp.zeros(n)
    cupyx.scatter_max(out, idx, vals)
    return out


def make_lu(
    rows: Array, cols: Array, n: int, xp: Any, dtype: str = "float32"
) -> Any:  # Any: module, LU
    return CpuLU(rows, cols, n) if xp is np else GpuLU(rows, cols, n, dtype)


# ------------------------------------------------------------------ flow


class Flow:
    """The velocity on every face and the pressure in every flowing cell."""

    def __init__(
        self, g: Grid, f: Faces, rho: np.ndarray, mu: np.ndarray, xp: Any
    ) -> None:  # Any: module
        self.g, self.f, self.xp = g, f, xp
        self.rho_c, self.mu_c = rho, mu
        """Per cell (the cell's zone's), kg/m3 and Pa s."""
        self.pid = np.full(g.N, -1, np.int64)
        self.pid[g.flow] = np.arange(int(g.flow.sum()))
        self.npc = int(g.flow.sum())
        self.uid = np.full(f.nf, -1, np.int64)
        unknown = f.kind != INLET
        self.uid[unknown] = self.npc + np.arange(int(unknown.sum()))
        self.nu = self.npc + int(unknown.sum())
        self.u = xp.asarray(f.u0.copy())
        self.p = xp.zeros(g.N)
        self.lu: Any = None  # Any: CpuLU or GpuLU
        self.replans = 0
        self._static()

    def _static(self) -> None:  # noqa: PLR0915 - one stencil, built in one place
        """Everything of the momentum stencil that does not depend on the velocities."""
        g, f, xp = self.g, self.f, self.xp

        def dev(d: dict[str, Any]) -> dict[str, Any]:  # Any: arrays and scalars
            return {k: (xp.asarray(v) if isinstance(v, np.ndarray) else v) for k, v in d.items()}

        self.S: list[dict[str, Any]] = []  # Any: arrays and scalars
        for a in range(3):
            rows = np.flatnonzero((f.kind == 0) & (f.ax == a))
            L, R = f.L[rows], f.R[rows]
            hL, hR, A = g.h[a][L], g.h[a][R], g.area[a][L]
            mu, rho = self.mu_c[L], self.rho_c[L]
            S: dict[str, Any] = {  # Any: arrays
                "rows": rows, "L": L, "R": R, "A": A, "rho": rho,
                "fp": f.up[a, R], "fm": f.dn[a, L], "Dp": mu * A / hR, "Dm": mu * A / hL,
            }  # fmt: skip
            trans = []
            for t in (1, 2):
                b = (a + t) % 3
                c3 = 3 - a - b
                for s in (1, -1):
                    d = 2 * b + (0 if s > 0 else 1)
                    Ln, Rn = g.nbf[d, L], g.nbf[d, R]
                    cn = (Ln >= 0).astype(np.int8) + (Rn >= 0).astype(np.int8)
                    hb = g.h[b][L]
                    hbn = np.where(Ln >= 0, g.h[b][np.maximum(Ln, 0)], hb)
                    w3 = g.h[c3][L]
                    area = 0.5 * (hL + hR) * w3
                    gc = np.where(cn >= 1, mu * area / (0.5 * (hb + hbn)), mu * area / (0.5 * hb))
                    fbL = f.up[b, L] if s > 0 else f.dn[b, L]
                    fbR = f.up[b, R] if s > 0 else f.dn[b, R]
                    if b == g.flat:
                        gc = np.zeros_like(gc)  # a 2D case's depth: no shear across the plane
                    # Beside an outlet the boundary is open: no shear along it.
                    open_side = (
                        (Ln < 0)
                        & (fbL >= 0) & (f.kind[np.maximum(fbL, 0)] == OUTLET)
                        & (fbR >= 0) & (f.kind[np.maximum(fbR, 0)] == OUTLET)
                    )  # fmt: skip
                    gc = np.where(open_side, 0.0, gc)
                    nbf = np.where(cn == 2, f.up[a, np.maximum(Ln, 0)], -1)
                    trans.append(
                        dev({"s": s, "gc": gc, "nbf": nbf, "fbL": fbL, "fbR": fbR,
                             "wL": 0.5 * hL * w3, "wR": 0.5 * hR * w3, "rho": rho})
                    )  # fmt: skip
            S = dev(S)
            S["trans"] = trans
            self.S.append(S)
        self.uid_x = xp.asarray(self.uid)
        self.pid_x = xp.asarray(self.pid)
        # Continuity of every flowing cell; a known (inlet) face goes to the right-hand side.
        fl = np.flatnonzero(g.flow)
        cr, cc, cv, kr, kv = [], [], [], [], []
        for a in range(3):
            for sgn, F in ((1.0, f.up[a, fl]), (-1.0, f.dn[a, fl])):
                m = F >= 0
                Aa = g.area[a][fl[m]]
                u_id = self.uid[F[m]]
                k = u_id >= 0
                cr.append(self.pid[fl[m]][k])
                cc.append(u_id[k])
                cv.append(sgn * Aa[k])
                kr.append(self.pid[fl[m]][~k])
                kv.append(-sgn * Aa[~k] * f.u0[F[m]][~k])
        # An outlet face's row: its cell's pressure is the outlet's.
        o = np.flatnonzero(f.kind == OUTLET)
        Ao = np.choose(f.ax[o], [g.area[0][f.C[o]], g.area[1][f.C[o]], g.area[2][f.C[o]]])
        cr.append(self.uid[o])
        cc.append(self.pid[f.C[o]])
        cv.append(Ao)
        self.cont = tuple(xp.asarray(np.concatenate(z)) for z in (cr, cc, cv))
        b0 = np.zeros(self.nu)
        np.add.at(b0, np.concatenate(kr), np.concatenate(kv))
        b0[self.uid[o]] += f.pout[o] * Ao
        self.b_cont = xp.asarray(b0)

    def assemble(self) -> tuple[Array, Array, Array, Array]:
        xp = self.xp
        u = self.u

        def uval(F: Array) -> Array:
            return xp.where(F >= 0, u[xp.maximum(F, 0)], 0.0)

        R_, C_, V_ = [], [], []
        b = self.b_cont.copy()
        for S in self.S:
            rows_u = self.uid_x[S["rows"]]
            uP = u[S["rows"]]
            diag = xp.zeros(rows_u.size)
            rhs = xp.zeros(rows_u.size)
            A, rho = S["A"], S["rho"]
            Fp = rho * 0.5 * (uP + uval(S["fp"])) * A
            Fm = rho * 0.5 * (uval(S["fm"]) + uP) * A
            for F, coef in (
                (S["fp"], S["Dp"] + xp.maximum(-Fp, 0.0)),
                (S["fm"], S["Dm"] + xp.maximum(Fm, 0.0)),
            ):
                diag = diag + coef
                uidF = xp.where(F >= 0, self.uid_x[xp.maximum(F, 0)], -1)
                m = uidF >= 0
                R_.append(rows_u[m])
                C_.append(uidF[m])
                V_.append(-coef[m])
                rhs = rhs + xp.where((F >= 0) & (uidF < 0), coef * uval(F), 0.0)  # inlets
            for tr in S["trans"]:
                Ft = tr["rho"] * (uval(tr["fbL"]) * tr["wL"] + uval(tr["fbR"]) * tr["wR"])
                coef = tr["gc"] + xp.maximum(-tr["s"] * Ft, 0.0)
                diag = diag + coef  # a neighbour face, or a wall at rest
                uidF = xp.where(tr["nbf"] >= 0, self.uid_x[xp.maximum(tr["nbf"], 0)], -1)
                m = uidF >= 0
                R_.append(rows_u[m])
                C_.append(uidF[m])
                V_.append(-coef[m])
            R_ += [rows_u, rows_u, rows_u]
            C_ += [rows_u, self.pid_x[S["R"]], self.pid_x[S["L"]]]
            V_ += [diag, A, -A]
            b[rows_u] += rhs
        R_.append(self.cont[0])
        C_.append(self.cont[1])
        V_.append(self.cont[2])
        return xp.concatenate(R_), xp.concatenate(C_), xp.concatenate(V_), b

    def state(self) -> Array:
        xp = self.xp
        x = xp.zeros(self.nu)
        x[: self.npc] = self.p[xp.asarray(np.flatnonzero(self.pid >= 0))]
        unknown = self.uid_x >= 0
        x[self.uid_x[unknown]] = self.u[unknown]
        return x

    def set_state(self, x: Array) -> None:
        xp = self.xp
        self.p[xp.asarray(np.flatnonzero(self.pid >= 0))] = x[: self.npc]
        unknown = self.uid_x >= 0
        self.u[unknown] = x[self.uid_x[unknown]]

    def picard(
        self,
        max_iter: int = 60,
        tol: float = 1e-5,
        refactor_above: float = 0.02,
        say: Any = None,  # Any: a callable taking one dict
    ) -> list[dict[str, Any]]:  # Any: JSON
        xp = self.xp
        hist: list[dict[str, Any]] = []  # Any: JSON
        x = self.state()
        scale = float(xp.abs(self.u).max()) or 1.0
        unknown = self.uid_x[self.uid_x >= 0]
        for it in range(max_iter):
            rows, cols, vals, b = self.assemble()
            if self.lu is None:
                self.lu = make_lu(rows, cols, self.nu, xp)
            fresh = it == 0 or (bool(hist) and hist[-1]["change"] > refactor_above)
            if not fresh:
                A = self.lu.matrix(vals)
                xn = x + self.lu.solve(b - A @ x, A=A, refine=2, tol=1e-3)  # stale factors
                fresh = not self.lu.last_residual < 0.05
            if fresh:
                self.lu.factor(vals)
                xn = self.lu.solve(b)
                if xp is not np and not self.lu.last_residual < 1e-7:
                    # A float32 factorisation with pivots chosen for an earlier matrix can break
                    # down: plan again for this matrix, then fall back to float64.
                    for dtype in ("float32", "float64"):
                        keep = dict(self.lu.timing)
                        self.lu.free()
                        self.lu = make_lu(rows, cols, self.nu, xp, dtype)
                        self.lu.timing = keep
                        self.lu.factor(vals)
                        xn = self.lu.solve(b)
                        self.replans += 1
                        if self.lu.last_residual < 1e-7:
                            break
            change = float(xp.abs(xn[unknown] - x[unknown]).max()) / scale if unknown.size else 0.0
            x = xn
            self.set_state(x)
            scale = float(xp.abs(self.u).max()) or 1.0
            hist.append({"step": it + 1, "change": change, "kind": "factor" if fresh else "reuse",
                         "residual": self.lu.last_residual})  # fmt: skip
            if say is not None:
                say(hist[-1])
            if change < tol:
                break
        return hist


# ------------------------------------------------------------------ energy


def energy(
    g: Grid,
    f: Faces,
    u: np.ndarray,
    rho_cp: np.ndarray,
    kappa: np.ndarray,
    t_in: np.ndarray,
    walls: tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray],
    xp: Any,  # Any: module
) -> tuple[np.ndarray, dict[str, Any]]:  # Any: JSON
    """The temperature of every cell that is not void (NaN in void cells), K.

    ``rho_cp`` and ``kappa`` are per cell; ``t_in`` per face (an inlet's temperature); ``walls``
    the thermal boundary faces: cell, direction, kind (``WALL_T`` or ``WALL_Q``) and value (K, or
    W/m2 into the body)."""
    act = g.kf > 0
    tid = np.full(g.N, -1, np.int64)
    tid[act] = np.arange(int(act.sum()))
    n = int(act.sum())
    R_, C_, V_ = [], [], []
    b = np.zeros(n)
    diag = np.zeros(n)
    for a in range(3):
        c = np.flatnonzero(act & (g.nb[2 * a] >= 0))
        r = g.nb[2 * a, c]
        G = g.area[a][c] / (0.5 * g.h[a][c] / kappa[c] + 0.5 * g.h[a][r] / kappa[r])
        R_ += [tid[c], tid[r]]
        C_ += [tid[r], tid[c]]
        V_ += [-G, -G]
        np.add.at(diag, tid[c], G)
        np.add.at(diag, tid[r], G)
    A_f = np.choose(f.ax, [g.area[0][f.cell], g.area[1][f.cell], g.area[2][f.cell]])
    heat = u * A_f * rho_cp[f.cell]  # W/K, + along the axis
    inn = f.kind == 0
    L, R, m_ = f.L[inn], f.R[inn], heat[inn]
    np.add.at(diag, tid[L], np.maximum(m_, 0))
    R_.append(tid[L])
    C_.append(tid[R])
    V_.append(-np.maximum(-m_, 0))
    np.add.at(diag, tid[R], np.maximum(-m_, 0))
    R_.append(tid[R])
    C_.append(tid[L])
    V_.append(-np.maximum(m_, 0))
    bnd = np.flatnonzero(f.kind > 0)
    out = np.where(f.high[bnd], heat[bnd], -heat[bnd])  # W/K out of the fluid
    np.add.at(diag, tid[f.C[bnd]], np.maximum(out, 0))
    np.add.at(b, tid[f.C[bnd]], np.maximum(-out, 0) * t_in[bnd])
    held = _walls(g, walls, kappa, act, tid, diag, b)
    R_.append(np.arange(n))
    C_.append(np.arange(n))
    V_.append(diag)
    rows, cols, vals = (xp.asarray(np.concatenate(z)) for z in (R_, C_, V_))
    lu = make_lu(rows, cols, n, xp)
    lu.factor(vals)
    T = lu.solve(xp.asarray(b), refine=8, tol=1e-11)
    residual = lu.last_residual
    timing = dict(lu.timing)
    lu.free()
    Tn = np.full(g.N, np.nan)
    Tn[act] = T.get() if xp is not np else T
    fluxed, cells, conductance, temperature = held
    heat_in = fluxed + float((conductance * (temperature - Tn[cells])).sum())
    heat_out = float((np.maximum(out, 0) * Tn[f.C[bnd]] - np.maximum(-out, 0) * t_in[bnd]).sum())
    return Tn, {"residual": residual, "timing": timing, "heat_in": heat_in, "heat_out": heat_out}


def _walls(
    g: Grid,
    walls: tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray],
    kappa: np.ndarray,
    act: np.ndarray,
    tid: np.ndarray,
    diag: np.ndarray,
    b: np.ndarray,
) -> tuple[float, np.ndarray, np.ndarray, np.ndarray]:
    """Add the thermal walls to the energy system (in place): a held temperature through the half
    cell's conductance, a heat flux as a source. Returns the flux walls' heat (W) and, for the
    held walls, their cells, conductances (W/K) and temperatures, for the balance."""
    wc, wd, wk, wv = walls
    keep = act[wc]
    wc, wd, wk, wv = wc[keep], wd[keep], wk[keep], wv[keep]
    wa = wd // 2
    area = np.choose(wa, [g.area[0][wc], g.area[1][wc], g.area[2][wc]])
    half = 0.5 * np.choose(wa, [g.h[0][wc], g.h[1][wc], g.h[2][wc]])
    fixed = wk == WALL_T
    G = area[fixed] / (half[fixed] / kappa[wc[fixed]])
    np.add.at(diag, tid[wc[fixed]], G)
    np.add.at(b, tid[wc[fixed]], G * wv[fixed])
    flux = wk == WALL_Q
    np.add.at(b, tid[wc[flux]], wv[flux] * area[flux])
    return float((wv[flux] * area[flux]).sum()), wc[fixed], G, wv[fixed]


# ------------------------------------------------------------------ the process


def solve(
    problem: dict[str, np.ndarray], backend: str, say: Any = None
) -> dict[str, Any]:  # Any: callable; JSON and arrays
    """Solve one problem (the arrays ``stokes.fast.confirm.build`` writes)."""
    if backend == "gpu":
        import cupy as xp
    else:
        xp = np
    shape = tuple(int(v) for v in problem["shape"])
    g = Grid(
        (shape[0], shape[1], shape[2]),
        [problem["h0"], problem["h1"], problem["h2"]],
        problem["kind"],
        problem["zone"],
        problem["flow_on"],
        int(problem["flat"]),
    )
    bcell, bdir = problem["bcell"].astype(np.int64), problem["bdir"].astype(np.int64)
    bkind, bval = problem["bkind"].astype(np.int64), problem["bval"].astype(float)
    f = Faces(g, bcell, bdir, bkind, bval)
    zone = np.maximum(g.zone, 0)
    rho = problem["rho"][zone]
    mu = problem["mu"][zone]
    started = time.perf_counter()
    fl = Flow(g, f, rho, mu, xp)
    hist = (
        fl.picard(max_iter=int(problem["max_iter"]), tol=float(problem["tol"]), say=say)
        if fl.nu
        else []
    )
    flow_s = time.perf_counter() - started
    u = fl.u.get() if xp is not np else np.asarray(fl.u)
    p = fl.p.get() if xp is not np else np.asarray(fl.p)
    result: dict[str, Any] = {  # Any: JSON and arrays
        "u_face": u, "p": p, "face_kind": f.kind, "face_cell": f.cell, "face_axis": f.ax,
        "face_high": f.high, "face_low": f.L, "face_high_cell": f.R,
        "history": hist, "flow_s": flow_s, "replans": fl.replans,
        "timing": dict(fl.lu.timing) if fl.lu is not None else {},
        "unknowns": fl.nu,
    }  # fmt: skip
    if fl.lu is not None:
        fl.lu.free()
    if bool(problem["thermal"]):
        rho_cp = problem["rho"][zone] * problem["cp"][zone]
        kappa = np.maximum(problem["kappa"][zone], 1e-12)
        t_face = np.zeros(f.nf)
        port = (bkind == INLET) | (bkind == OUTLET)
        inlet_t = problem["btemp"].astype(float)[port][g.flow[bcell[port]]]
        t_face[f.kind > 0] = inlet_t
        walls = (bcell, bdir, bkind, bval)
        wall = (bkind == WALL_T) | (bkind == WALL_Q)
        t0 = time.perf_counter()
        T, info = energy(g, f, u, rho_cp, kappa, t_face, tuple(w[wall] for w in walls), xp)
        result["T"] = T
        result["energy"] = info
        result["energy_s"] = time.perf_counter() - t0
    return result


def main(argv: list[str]) -> int:
    source, target, backend = Path(argv[0]), Path(argv[1]), argv[2]
    with np.load(source, allow_pickle=False) as data:
        problem = {k: data[k] for k in data.files}

    def say(entry: dict[str, Any]) -> None:  # Any: JSON
        sys.stdout.write(json.dumps({"progress": entry}) + "\n")
        sys.stdout.flush()

    result = solve(problem, backend, say)
    arrays = {k: v for k, v in result.items() if isinstance(v, np.ndarray)}
    meta = {k: v for k, v in result.items() if not isinstance(v, np.ndarray)}
    meta["backend"] = backend
    np.savez(target, **arrays)  # type: ignore[arg-type]  # numpy's stub reads a key as allow_pickle
    target.with_suffix(target.suffix + ".json").write_text(json.dumps(meta), encoding="utf-8")
    sys.stdout.write(json.dumps({"done": True}) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
