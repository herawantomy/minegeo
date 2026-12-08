"""Triangle meshes: closure check, volume, point-in-solid and surface elevation.

A mesh is vertices ``(n, 3)`` and triangles ``(m, 3)`` of vertex indices. Solids must be closed (every edge shared by
exactly two triangles) for :meth:`Mesh.contains` to be meaningful; :meth:`Mesh.check` reports open and non-manifold
edges so a user knows before using a solid as a domain.

Point-in-solid uses a vertical ray: a point is inside when an odd number of triangles cross the vertical line through
it above the point. Points exactly on a triangle edge in plan view can be counted twice; inputs are nudged by a tiny
plan offset (1e-6 m) to make that practically impossible.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

_NUDGE = (1.234e-6, 2.345e-6)


@dataclass
class Mesh:
    """Vertices (``float`` x, y, z) and triangles (``int`` vertex indices) with a name."""

    vertices: np.ndarray
    triangles: np.ndarray
    name: str = ""

    def __post_init__(self):
        self.vertices = np.asarray(self.vertices, dtype=float).reshape(-1, 3)
        self.triangles = np.asarray(self.triangles, dtype=np.int64).reshape(-1, 3)
        if len(self.triangles) and (self.triangles.min() < 0 or self.triangles.max() >= len(self.vertices)):
            raise ValueError(f"mesh {self.name!r}: triangle index outside the vertex list")

    @property
    def bounds(self) -> tuple[np.ndarray, np.ndarray]:
        """Minimum and maximum corner ``(x, y, z)``."""
        return self.vertices.min(axis=0), self.vertices.max(axis=0)

    def welded(self, decimals: int = 3) -> Mesh:
        """Merge vertices that share coordinates (rounded to ``decimals``); drops triangles that collapse."""
        key = np.round(self.vertices, decimals)
        uniq, inv = np.unique(key, axis=0, return_inverse=True)
        tri = inv.ravel()[self.triangles]
        keep = (tri[:, 0] != tri[:, 1]) & (tri[:, 1] != tri[:, 2]) & (tri[:, 0] != tri[:, 2])
        return Mesh(uniq, tri[keep], self.name)

    def check(self) -> dict:
        """Counts of triangles, open edges (used once) and non-manifold edges (used more than twice), after welding.

        Returns:
            ``{"triangles", "open_edges", "nonmanifold_edges", "closed", "volume"}``; ``volume`` is the absolute
            enclosed volume (meaningful only when closed).
        """
        w = self.welded()
        t = w.triangles
        e = np.sort(np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]]), axis=1)
        _, cnt = np.unique(e, axis=0, return_counts=True)
        open_e, nonman = int((cnt == 1).sum()), int((cnt > 2).sum())
        return {"triangles": len(t), "open_edges": open_e, "nonmanifold_edges": nonman,
                "closed": open_e == 0 and nonman == 0, "volume": abs(self.signed_volume())}

    def signed_volume(self) -> float:
        """Signed enclosed volume (divergence theorem); the sign depends on triangle winding."""
        v = self.vertices - self.vertices.mean(axis=0)
        a, b, c = (v[self.triangles[:, i]] for i in range(3))
        return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0)

    def _crossings(self, xy: np.ndarray, cell: float):
        """Vertical-line crossings: (point index, triangle z) for every triangle whose plan view holds a point."""
        xy = xy + np.asarray(_NUDGE)
        v = self.vertices
        lo = xy.min(axis=0)
        cells = np.floor((xy - lo) / cell).astype(np.int64)
        order = np.lexsort((cells[:, 1], cells[:, 0]))
        keys = cells[order, 0] * 10_000_000 + cells[order, 1]
        uk, start = np.unique(keys, return_index=True)
        end = np.r_[start[1:], len(keys)]
        lookup = dict(zip(uk.tolist(), zip(start.tolist(), end.tolist())))
        pts_out, z_out = [], []
        tv = v[self.triangles]                                   # (m, 3 vertices, 3 coords)
        tmin = np.floor((tv[:, :, :2].min(axis=1) - lo) / cell).astype(np.int64)
        tmax = np.floor((tv[:, :, :2].max(axis=1) - lo) / cell).astype(np.int64)
        for t in range(len(tv)):
            cand = []
            for ci in range(tmin[t, 0], tmax[t, 0] + 1):
                for cj in range(tmin[t, 1], tmax[t, 1] + 1):
                    se = lookup.get(ci * 10_000_000 + cj)
                    if se:
                        cand.append(order[se[0]:se[1]])
            if not cand:
                continue
            idx = np.concatenate(cand)
            p = xy[idx]
            (x1, y1, z1), (x2, y2, z2), (x3, y3, z3) = tv[t]
            det = (y2 - y3) * (x1 - x3) + (x3 - x2) * (y1 - y3)
            if det == 0:
                continue                                         # vertical triangle: no plan area
            l1 = ((y2 - y3) * (p[:, 0] - x3) + (x3 - x2) * (p[:, 1] - y3)) / det
            l2 = ((y3 - y1) * (p[:, 0] - x3) + (x1 - x3) * (p[:, 1] - y3)) / det
            l3 = 1.0 - l1 - l2
            hit = (l1 >= 0) & (l2 >= 0) & (l3 >= 0)
            if hit.any():
                pts_out.append(idx[hit])
                z_out.append(l1[hit] * z1 + l2[hit] * z2 + l3[hit] * z3)
        if not pts_out:
            return np.empty(0, np.int64), np.empty(0)
        return np.concatenate(pts_out), np.concatenate(z_out)

    def contains(self, points: np.ndarray, cell: float | None = None) -> np.ndarray:
        """``True`` for points inside the closed solid.

        Args:
            points: ``(n, 3)`` x, y, z.
            cell: plan bucket size for the search (default: twice the median triangle plan size, at least 1 m).

        Returns:
            Boolean array of length ``n``.
        """
        pts = np.asarray(points, dtype=float).reshape(-1, 3)
        inside = np.zeros(len(pts), bool)
        if not len(pts) or not len(self.triangles):
            return inside
        lo, hi = self.bounds
        box = np.all((pts >= lo) & (pts <= hi), axis=1)
        if not box.any():
            return inside
        sub = np.flatnonzero(box)
        pi, z = self._crossings(pts[sub, :2], cell or self._cell())
        above = z > pts[sub[pi], 2]
        count = np.bincount(pi[above], minlength=len(sub))
        inside[sub] = count % 2 == 1
        return inside

    def surface_z(self, xy: np.ndarray, cell: float | None = None, how: str = "max") -> np.ndarray:
        """Elevation of a surface mesh (e.g. topography) under each plan point; NaN where the surface is absent.

        Args:
            xy: ``(n, 2)`` plan points.
            how: ``"max"`` or ``"min"`` when the vertical line crosses the mesh more than once.
        """
        q = np.asarray(xy, dtype=float).reshape(-1, 2)
        out = np.full(len(q), np.nan)
        lo, hi = self.bounds
        box = np.all((q >= lo[:2]) & (q <= hi[:2]), axis=1)
        if not box.any():
            return out
        sub = np.flatnonzero(box)
        pi, z = self._crossings(q[sub], cell or self._cell())
        if len(pi):
            agg = np.full(len(sub), -np.inf if how == "max" else np.inf)
            (np.maximum if how == "max" else np.minimum).at(agg, pi, z)
            ok = np.isfinite(agg)
            out[sub[ok]] = agg[ok]
        return out

    def _cell(self) -> float:
        tv = self.vertices[self.triangles]
        size = np.median((tv[:, :, :2].max(axis=1) - tv[:, :, :2].min(axis=1)).max(axis=1)) if len(tv) else 1.0
        return float(max(2.0 * size, 1.0))
