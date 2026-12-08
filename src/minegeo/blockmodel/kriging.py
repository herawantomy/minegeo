"""Ordinary block kriging with an anisotropic variogram - the "Standard" estimation level (decision A2).

The variogram is a nugget plus nested structures (spherical, exponential or Gaussian), all sharing one orientation:
``azimuth`` of the major axis (degrees clockwise from north), ``dip`` of the major axis (degrees, positive down)
and ``rake`` (rotation about the major axis). Each structure has its own ranges along the major, semi-major and
minor axes. The parameters are usually copied from the resource-model report (Standard level) or fitted in MineGeo
(Expert level, :mod:`minegeo.blockmodel.variogram`).

Blocks are estimated from composites of the same domain within a search ellipsoid (the variogram ranges times
``search_factor``), using block discretisation. Each block also gets the kriging variance and the slope of
regression. A block with fewer than ``min_samples`` composites stays empty (never zero).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

from minegeo.core.contract import grade_columns


@dataclass
class Structure:
    """One nested structure: model type, sill (partial) and ranges along major, semi-major and minor axes."""

    kind: str                                  # sph, exp, gau
    sill: float
    ranges: tuple[float, float, float]


@dataclass
class Variogram:
    """Nugget + nested structures sharing one orientation."""

    nugget: float
    structures: list[Structure] = field(default_factory=list)
    azimuth: float = 0.0
    dip: float = 0.0
    rake: float = 0.0

    @property
    def sill(self) -> float:
        return self.nugget + sum(s.sill for s in self.structures)

    def rotation(self) -> np.ndarray:
        """Rows: unit vectors of the major, semi-major and minor axes in (east, north, up)."""
        a, d, r = np.radians([self.azimuth, self.dip, self.rake])
        major = np.array([np.sin(a) * np.cos(d), np.cos(a) * np.cos(d), -np.sin(d)])
        semi0 = np.array([np.cos(a), -np.sin(a), 0.0])
        minor0 = np.cross(major, semi0)
        semi = np.cos(r) * semi0 + np.sin(r) * minor0
        minor = -np.sin(r) * semi0 + np.cos(r) * minor0
        return np.vstack([major, semi, minor])

    def gamma(self, vectors: np.ndarray) -> np.ndarray:
        """Variogram value for separation vectors (..., 3) in (east, north, up)."""
        v = np.asarray(vectors, float)
        local = v @ self.rotation().T
        dist0 = np.linalg.norm(v, axis=-1)
        g = np.where(dist0 > 1e-9, self.nugget, 0.0)
        for s in self.structures:
            h = np.linalg.norm(local / np.asarray(s.ranges, float), axis=-1)
            if s.kind == "sph":
                f = np.where(h < 1, 1.5 * h - 0.5 * h ** 3, 1.0)
            elif s.kind == "exp":
                f = 1 - np.exp(-3 * h)
            elif s.kind == "gau":
                f = 1 - np.exp(-3 * h ** 2)
            else:
                raise ValueError(f"unknown structure {s.kind!r}; use sph, exp or gau")
            g = g + s.sill * f
        return g

    def cov(self, vectors: np.ndarray) -> np.ndarray:
        return self.sill - self.gamma(vectors)

    def longest_ranges(self) -> np.ndarray:
        if not self.structures:
            raise ValueError("the variogram needs at least one structure")
        return np.max([s.ranges for s in self.structures], axis=0)

    def describe(self) -> str:
        parts = [f"nugget {self.nugget:g}"] + [f"{s.kind} {s.sill:g} "
                                                   f"({s.ranges[0]:g}/{s.ranges[1]:g}/{s.ranges[2]:g} m)"
                                             for s in self.structures]
        return ", ".join(parts) + f"; azimuth {self.azimuth:g}, dip {self.dip:g}, rake {self.rake:g}"


def parse_variogram(text: str, azimuth: float = 0.0, dip: float = 0.0, rake: float = 0.0) -> Variogram:
    """Read ``"nugget=0.2; sph 0.5 40/25/10; sph 0.3 120/80/20"`` (sill, then major/semi/minor ranges).

    Raises:
        ValueError: the text cannot be read.
    """
    nugget, structs = 0.0, []
    for part in str(text).replace(",", ";").split(";"):
        part = part.strip()
        if not part:
            continue
        if part.lower().startswith("nugget"):
            nugget = float(part.split("=", 1)[1] if "=" in part else part.split()[1])
            continue
        bits = part.split()
        if len(bits) != 3 or bits[0].lower() not in ("sph", "exp", "gau"):
            raise ValueError(f"'{part}' should look like 'sph 0.5 40/25/10' (type, sill, major/semi/minor ranges)")
        rng = [float(x) for x in bits[2].split("/")]
        if len(rng) == 1:
            rng *= 3
        if len(rng) != 3 or min(rng) <= 0:
            raise ValueError(f"'{part}': give three positive ranges, major/semi/minor")
        structs.append(Structure(bits[0].lower(), float(bits[1]), (rng[0], rng[1], rng[2])))
    if not structs:
        raise ValueError("give at least one structure, e.g. 'nugget=0.2; sph 0.8 50/30/10'")
    return Variogram(nugget, structs, azimuth, dip, rake)


def _disc(block: Sequence[float], n: Sequence[int]) -> np.ndarray:
    axes = [(np.arange(k) + 0.5) / k - 0.5 for k in n]
    g = np.stack(np.meshgrid(*axes, indexing="ij"), axis=-1).reshape(-1, 3)
    return g * np.asarray(block, float)


def kriging(blocks: pd.DataFrame, samples: pd.DataFrame, model: Variogram, grades: list[str] | None = None, *,
            search_factor: float = 1.0, max_samples: int = 16, min_samples: int = 4,
            discretisation: Sequence[int] = (2, 2, 2), by_domain: bool = True) -> pd.DataFrame:
    """Ordinary block kriging of grade columns into blocks.

    Args:
        blocks: block table with ``x, y, z, dx, dy, dz`` (and ``domain`` when estimating by domain).
        samples: composites with ``x, y, z``, grade columns and optional ``domain``.
        model: variogram (in grade units squared; a standardised variogram works too).
        grades: grade columns to estimate (default: every ``<El>_<unit>`` column).
        search_factor: search ellipsoid = longest variogram ranges x this factor.
        max_samples, min_samples: most and fewest composites per block.
        discretisation: points per block along x, y, z for the block average.
        by_domain: use only composites of the block's domain.

    Returns:
        A copy of ``blocks`` with the grades, ``n_samples``, ``kv`` (kriging variance) and ``slope`` (slope of
        regression) of the first grade, and ``est_method``.
    """
    grades = grades or list(grade_columns(samples.columns))
    for what, table, need in (("samples", samples, ["x", "y", "z", *grades]),
                              ("blocks", blocks, ["x", "y", "z", "dx", "dy", "dz"])):
        missing = [c for c in need if c not in table.columns]
        if missing:
            raise ValueError(f"the {what} table has no column(s) {', '.join(missing)}")
    out = blocks.copy()
    for g in grades:
        out[g] = np.nan
    out["n_samples"], out["kv"], out["slope"] = 0, np.nan, np.nan
    out["est_method"] = f"OK {model.describe()}; search x{search_factor:g}, {min_samples}-{max_samples} samples"
    rot = model.rotation()
    search = model.longest_ranges() * search_factor
    to_search = lambda xyz: (xyz @ rot.T) / search                     # noqa: E731 - unit ellipsoid = 1
    use_dom = by_domain and "domain" in blocks.columns and "domain" in samples.columns
    groups = blocks.groupby("domain").groups if use_dom else {None: blocks.index}
    for dom, idx in groups.items():
        pool = samples if dom is None else samples[samples["domain"] == dom]
        pool = pool.dropna(subset=["x", "y", "z"])
        bl = blocks.loc[idx]
        size = bl[["dx", "dy", "dz"]].to_numpy(float)
        centres = bl[["x", "y", "z"]].to_numpy(float)
        for gi, g in enumerate(grades):
            smp = pool.dropna(subset=[g])
            if smp.empty:
                continue
            xyz = smp[["x", "y", "z"]].to_numpy(float)
            val = smp[g].to_numpy(float)
            tree = cKDTree(to_search(xyz))
            k = min(max_samples, len(smp))
            dist, nn = tree.query(to_search(centres), k=k, distance_upper_bound=1.0)
            dist, nn = dist.reshape(len(centres), k), nn.reshape(len(centres), k)
            est = np.full(len(centres), np.nan)
            nsm = np.zeros(len(centres), int)
            kv = np.full(len(centres), np.nan)
            sl = np.full(len(centres), np.nan)
            cache: dict[tuple, tuple[np.ndarray, float]] = {}
            for b in range(len(centres)):
                sel = nn[b][np.isfinite(dist[b])]
                n = len(sel)
                nsm[b] = n
                if n < min_samples:
                    continue
                key = tuple(size[b])
                if key not in cache:
                    d = _disc(size[b], discretisation)
                    cbb = float(model.cov(d[:, None, :] - d[None, :, :]).mean())
                    cache[key] = (d, cbb)
                d, cbb = cache[key]
                p = xyz[sel]
                a = np.ones((n + 1, n + 1))
                a[:n, :n] = model.cov(p[:, None, :] - p[None, :, :])
                a[n, n] = 0.0
                rhs = np.ones(n + 1)
                rhs[:n] = model.cov((centres[b] + d)[None, :, :] - p[:, None, :]).mean(axis=1)
                try:
                    sol = np.linalg.solve(a, rhs)
                except np.linalg.LinAlgError:
                    sol = np.linalg.lstsq(a, rhs, rcond=None)[0]
                w, mu = sol[:n], sol[n]
                est[b] = float(w @ val[sel])
                if gi == 0:
                    kv[b] = cbb - float(w @ rhs[:n]) - mu
                    denom = cbb - kv[b] + 2 * abs(mu)
                    sl[b] = (cbb - kv[b] + abs(mu)) / denom if denom > 0 else np.nan
            out.loc[idx, g] = est
            if gi == 0:
                out.loc[idx, "n_samples"] = nsm
                out.loc[idx, "kv"] = kv
                out.loc[idx, "slope"] = sl
    return out
