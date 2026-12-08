"""Regular block grids and inverse-distance (IDW) grade estimation - the "Simple" estimation level (decision A2).

Blocks are estimated from composites of the same domain only, when a ``domain`` column is given on both. A block
gets a grade when at least ``min_samples`` composites lie within ``radius``; otherwise it stays empty (never zero).
Every block keeps the number of composites used and the distance to the nearest one, and the estimation method is
recorded so reports can print it.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

from minegeo.core.contract import grade_columns


def make_grid(origin: tuple[float, float, float], block: tuple[float, float, float],
              count: tuple[int, int, int]) -> pd.DataFrame:
    """Block centres of a regular grid.

    Args:
        origin: lower-left-bottom corner of the grid (x, y, z).
        block: block size (dx, dy, dz).
        count: number of blocks (nx, ny, nz).

    Returns:
        Contract ``block`` table: ``x, y, z, dx, dy, dz`` (block centres), plus ``ix, iy, iz`` indices.
    """
    (x0, y0, z0), (dx, dy, dz), (nx, ny, nz) = origin, block, count
    ix, iy, iz = np.meshgrid(np.arange(nx), np.arange(ny), np.arange(nz), indexing="ij")
    return pd.DataFrame({"x": x0 + (ix.ravel() + 0.5) * dx, "y": y0 + (iy.ravel() + 0.5) * dy,
                         "z": z0 + (iz.ravel() + 0.5) * dz, "dx": float(dx), "dy": float(dy), "dz": float(dz),
                         "ix": ix.ravel(), "iy": iy.ravel(), "iz": iz.ravel()})


def idw(blocks: pd.DataFrame, samples: pd.DataFrame, grades: list[str] | None = None, *, power: float = 2.0,
        radius: float = 50.0, max_samples: int = 16, min_samples: int = 2, by_domain: bool = True) -> pd.DataFrame:
    """Inverse-distance estimate of grade columns into blocks.

    Args:
        blocks: block table with ``x, y, z`` (and ``domain`` when estimating by domain).
        samples: composites with ``x, y, z``, grade columns and optional ``domain``.
        grades: grade columns to estimate (default: every ``<El>_<unit>`` column of ``samples``).
        power: inverse-distance power.
        radius: search radius, m.
        max_samples, min_samples: most and fewest composites used per block.
        by_domain: use only composites of the block's domain.

    Returns:
        A copy of ``blocks`` with the grades, ``n_samples``, ``nearest_m`` and ``est_method`` columns.
    """
    grades = grades or list(grade_columns(samples.columns))
    out = blocks.copy()
    for g in grades:
        out[g] = np.nan
    out["n_samples"] = 0
    out["nearest_m"] = np.nan
    out["est_method"] = f"IDW power {power:g}, radius {radius:g} m, {min_samples}-{max_samples} samples"
    use_dom = by_domain and "domain" in blocks.columns and "domain" in samples.columns
    groups = blocks.groupby("domain").groups if use_dom else {None: blocks.index}
    for dom, idx in groups.items():
        smp = samples if dom is None else samples[samples["domain"] == dom]
        smp = smp.dropna(subset=["x", "y", "z"])
        if smp.empty:
            continue
        tree = cKDTree(smp[["x", "y", "z"]].to_numpy(float))
        pts = blocks.loc[idx, ["x", "y", "z"]].to_numpy(float)
        k = min(max_samples, len(smp))
        dist, nn = tree.query(pts, k=k, distance_upper_bound=radius)
        dist, nn = np.atleast_2d(dist).reshape(len(pts), k), np.atleast_2d(nn).reshape(len(pts), k)
        found = np.isfinite(dist)
        n = found.sum(axis=1)
        out.loc[idx, "n_samples"] = n
        out.loc[idx, "nearest_m"] = np.where(n > 0, dist[:, 0], np.nan)
        w = np.where(found, 1.0 / np.maximum(dist, 0.1) ** power, 0.0)
        nn = np.where(found, nn, 0)
        for g in grades:
            vals = smp[g].to_numpy(float)[nn]
            ok = found & ~np.isnan(vals)
            ww = np.where(ok, w, 0.0)
            est = np.where(ok.sum(axis=1) >= min_samples,
                           (ww * np.nan_to_num(vals)).sum(axis=1) / np.where(ww.sum(axis=1) > 0, ww.sum(axis=1), 1),
                           np.nan)
            out.loc[idx, g] = est
    return out
