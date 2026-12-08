"""Survey depletion: which blocks were mined between two surveys.

Open pit: two surfaces given as regular grids of ``x, y, z`` points (e.g. last month's and this month's pickup). A
block is mined in the period when its centre lies below the earlier surface and above the later one.

Underground development: a drive surveyed as a centreline of face positions (``chainage, x, y, z``) with a width
and height. A block is mined in the period when its centre lies inside the drive's box between the earlier and the
later face chainage.

``deplete_between_surfaces`` and ``deplete_drive`` test block centres (a block is mined or not);
``deplete_fraction`` gives the mined part of each block between two surfaces.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.interpolate import RegularGridInterpolator


def surface_function(surface: pd.DataFrame):
    """Elevation function z(x, y) from a regular grid of ``x, y, z`` points (bilinear; NaN outside the grid)."""
    xs, ys = np.sort(surface["x"].unique()), np.sort(surface["y"].unique())
    grid = surface.pivot_table(index="x", columns="y", values="z").reindex(index=xs, columns=ys).to_numpy(float)
    f = RegularGridInterpolator((xs, ys), grid, bounds_error=False, fill_value=np.nan)
    return lambda x, y: f(np.column_stack([np.asarray(x, float), np.asarray(y, float)]))


def deplete_between_surfaces(blocks: pd.DataFrame, before: pd.DataFrame, after: pd.DataFrame) -> np.ndarray:
    """Boolean mask of blocks mined between the ``before`` and ``after`` surfaces (block centre test)."""
    zb, za = surface_function(before), surface_function(after)
    x, y, z = blocks["x"].to_numpy(float), blocks["y"].to_numpy(float), blocks["z"].to_numpy(float)
    top, bottom = zb(x, y), za(x, y)
    return (z < top) & (z > bottom) & np.isfinite(top) & np.isfinite(bottom)


def deplete_fraction(blocks: pd.DataFrame, before: pd.DataFrame, after: pd.DataFrame,
                     subdivisions: int = 4) -> np.ndarray:
    """Part of each block (0-1) mined between the ``before`` and ``after`` surfaces (partial blocks).

    Each block footprint is split into ``subdivisions`` x ``subdivisions`` columns; in every column the mined
    thickness is the overlap of [after, before] with the block's height. The fraction is the mean over the columns.
    Columns where a surface is missing count as not mined.
    """
    n = max(1, int(subdivisions))
    zb, za = surface_function(before), surface_function(after)
    off = (np.arange(n) + 0.5) / n - 0.5
    ox, oy = np.meshgrid(off, off, indexing="ij")
    x = blocks["x"].to_numpy(float)[:, None] + ox.ravel()[None, :] * blocks["dx"].to_numpy(float)[:, None]
    y = blocks["y"].to_numpy(float)[:, None] + oy.ravel()[None, :] * blocks["dy"].to_numpy(float)[:, None]
    top = zb(x.ravel(), y.ravel()).reshape(x.shape)
    bot = za(x.ravel(), y.ravel()).reshape(x.shape)
    z, dz = blocks["z"].to_numpy(float)[:, None], blocks["dz"].to_numpy(float)[:, None]
    lo, hi = z - dz / 2, z + dz / 2
    thick = np.clip(np.minimum(hi, top) - np.maximum(lo, bot), 0.0, None)
    thick = np.where(np.isfinite(thick), thick, 0.0)
    return (thick / dz).mean(axis=1)


def deplete_drive(blocks: pd.DataFrame, centreline: pd.DataFrame, chainage_from: float, chainage_to: float,
                  width: float, height: float) -> np.ndarray:
    """Boolean mask of blocks inside a drive between two face chainages.

    Args:
        blocks: block table with ``x, y, z``.
        centreline: drive centreline at floor level, ``chainage, x, y, z`` in chainage order.
        chainage_from, chainage_to: face chainage at the earlier and the later survey.
        width, height: drive profile, m (box: centreline +/- width/2, floor to floor + height).
    """
    c = centreline.sort_values("chainage")
    ch, P = c["chainage"].to_numpy(float), c[["x", "y", "z"]].to_numpy(float)
    B = blocks[["x", "y", "z"]].to_numpy(float)
    mined = np.zeros(len(B), dtype=bool)
    for i in range(len(ch) - 1):
        a, b = max(ch[i], chainage_from), min(ch[i + 1], chainage_to)
        if b <= a:
            continue
        p0, p1 = P[i], P[i + 1]
        seg = p1 - p0
        L = np.linalg.norm(seg[:2])
        if L == 0:
            continue
        u = np.r_[seg[:2] / L, 0.0]                       # along the drive, in plan
        v = np.array([-u[1], u[0], 0.0])                  # across the drive
        rel = B - p0
        s = rel @ u                                       # distance along this segment
        t0, t1 = a - ch[i], b - ch[i]
        floor = p0[2] + seg[2] * np.clip(s / L, 0, 1)
        inside = (s >= t0) & (s < t1) & (np.abs(rel @ v) <= width / 2) & (B[:, 2] >= floor) & \
                 (B[:, 2] <= floor + height)
        mined |= inside
    return mined
