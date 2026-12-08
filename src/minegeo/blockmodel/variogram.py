"""Experimental variograms and a simple model fit - the "Expert" estimation level (decision A2).

``experimental`` computes the semivariogram of one grade, omnidirectional or along a direction (azimuth / dip with
an angle tolerance and a bandwidth). ``fit_spherical`` fits a nugget plus one spherical structure to it, weighted
by the number of pairs. ``directional_model`` does this along the major, semi-major and minor axes and returns a
:class:`~minegeo.blockmodel.kriging.Variogram` as a starting model; the geologist checks it before using it.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.optimize import least_squares
from scipy.spatial import cKDTree

from minegeo.blockmodel.kriging import Structure, Variogram

MAX_POINTS = 4000


def _direction(azimuth: float, dip: float) -> np.ndarray:
    a, d = np.radians([azimuth, dip])
    return np.array([np.sin(a) * np.cos(d), np.cos(a) * np.cos(d), -np.sin(d)])


def experimental(samples: pd.DataFrame, grade: str, lag: float, n_lags: int, *, azimuth: float | None = None,
                 dip: float = 0.0, angle_tol: float = 22.5, bandwidth: float | None = None,
                 seed: int = 0) -> pd.DataFrame:
    """Experimental semivariogram of ``grade``.

    Args:
        samples: composites with ``x, y, z`` and the grade column.
        grade: grade column.
        lag, n_lags: lag spacing (m) and number of lags; pairs within lag/2 of each lag centre are used.
        azimuth, dip: direction (None = omnidirectional).
        angle_tol: half-angle of the direction cone, degrees.
        bandwidth: largest distance from the direction line, m (None = no limit).
        seed: random seed when more than 4,000 composites are thinned for speed.

    Returns:
        One row per lag: ``lag``, ``distance`` (mean pair distance), ``gamma``, ``pairs``.
    """
    s = samples.dropna(subset=["x", "y", "z", grade])
    if len(s) > MAX_POINTS:
        s = s.sample(MAX_POINTS, random_state=seed)
    xyz = s[["x", "y", "z"]].to_numpy(float)
    v = s[grade].to_numpy(float)
    pairs = cKDTree(xyz).query_pairs(r=lag * (n_lags + 0.5), output_type="ndarray")
    rows = [{"lag": (k + 1) * lag, "distance": np.nan, "gamma": np.nan, "pairs": 0} for k in range(n_lags)]
    if len(pairs) == 0:
        return pd.DataFrame(rows)
    d = xyz[pairs[:, 1]] - xyz[pairs[:, 0]]
    h = np.linalg.norm(d, axis=1)
    keep = h > 1e-9
    if azimuth is not None:
        u = _direction(azimuth, dip)
        along = np.abs(d @ u)
        cosang = along / np.where(h > 0, h, 1)
        keep &= cosang >= np.cos(np.radians(angle_tol))
        if bandwidth is not None:
            keep &= np.sqrt(np.maximum(h ** 2 - along ** 2, 0)) <= bandwidth
    sq = 0.5 * (v[pairs[:, 1]] - v[pairs[:, 0]]) ** 2
    k = np.rint(h / lag).astype(int) - 1
    for i in range(n_lags):
        m = keep & (k == i) & (np.abs(h - (i + 1) * lag) <= lag / 2)
        if m.any():
            rows[i].update(distance=float(h[m].mean()), gamma=float(sq[m].mean()), pairs=int(m.sum()))
    return pd.DataFrame(rows)


def fit_spherical(exp: pd.DataFrame, max_range: float | None = None) -> dict:
    """Fit nugget + one spherical structure to an experimental variogram (weighted by pairs).

    Returns:
        ``{"nugget", "sill", "range", "rmse"}`` (``sill`` is the partial sill of the structure).

    Raises:
        ValueError: fewer than three lags with pairs.
    """
    e = exp.dropna(subset=["gamma"])
    e = e[e["pairs"] > 0]
    if len(e) < 3:
        raise ValueError("not enough pairs to fit a variogram - use a longer lag or more lags")
    h, g, w = e["distance"].to_numpy(), e["gamma"].to_numpy(), np.sqrt(e["pairs"].to_numpy(float))
    top = float(g.max())
    hmax = max_range or float(h.max()) * 1.5

    def model(p, x):
        c0, c, a = p
        r = np.minimum(x / a, 1.0)
        return c0 + c * (1.5 * r - 0.5 * r ** 3)

    res = least_squares(lambda p: w * (model(p, h) - g), x0=[0.1 * top, 0.9 * top, float(h.mean())],
                        bounds=([0, 0, h.min() * 0.5], [top * 2, top * 3, hmax]))
    c0, c, a = res.x
    rmse = float(np.sqrt(np.average((model(res.x, h) - g) ** 2, weights=w ** 2)))
    return {"nugget": float(c0), "sill": float(c), "range": float(a), "rmse": rmse}


def directional_model(samples: pd.DataFrame, grade: str, lag: float, n_lags: int, *, azimuth: float = 0.0,
                      dip: float = 0.0, angle_tol: float = 22.5,
                      bandwidth: float | None = None) -> tuple[Variogram, pd.DataFrame]:
    """Fit along the major (azimuth / dip), semi-major and minor axes and combine into one starting model.

    The nugget and sill come from the major-axis fit; the three ranges from the three directional fits.

    Returns:
        ``(variogram, table)``; the table holds the experimental points of all three directions.
    """
    vg = Variogram(0.0, [Structure("sph", 1.0, (1.0, 1.0, 1.0))], azimuth, dip, 0.0)
    axes = vg.rotation()
    tables: list[pd.DataFrame] = []
    fits: dict[str, dict | None] = {}
    for name, u in zip(("major", "semi", "minor"), axes):
        az = float(np.degrees(np.arctan2(u[0], u[1]))) % 360
        dp = float(np.degrees(np.arcsin(np.clip(-u[2], -1, 1))))
        e = experimental(samples, grade, lag, n_lags, azimuth=az, dip=dp, angle_tol=angle_tol, bandwidth=bandwidth)
        e.insert(0, "direction", f"{name} (az {az:.0f}, dip {dp:.0f})")
        tables.append(e)
        try:
            fits[name] = fit_spherical(e)
        except ValueError:
            fits[name] = None
    major = fits["major"]
    if major is None:
        raise ValueError("not enough pairs along the major axis to fit a variogram")
    r = [float((fits[k] or major)["range"]) for k in ("major", "semi", "minor")]
    model = Variogram(major["nugget"], [Structure("sph", major["sill"], (r[0], r[1], r[2]))], azimuth, dip, 0.0)
    return model, pd.concat(tables, ignore_index=True)


def variogram_text(model: Variogram) -> str:
    """The model in the text form the kriging form reads, e.g. ``nugget=0.2; sph 0.8 60/40/15``."""
    return "; ".join([f"nugget={model.nugget:.4g}"] + [f"{s.kind} {s.sill:.4g} "
                                                      f"{s.ranges[0]:.4g}/{s.ranges[1]:.4g}/{s.ranges[2]:.4g}"
                                                      for s in model.structures])
