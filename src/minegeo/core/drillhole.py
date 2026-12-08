"""Drillhole desurvey by minimum curvature: hole traces and coordinates at any depth.

Between two survey stations the hole follows a circular arc (minimum curvature). Positions inside a segment are
found on the same arc, so a point at 37.5 m lies exactly on the trace drawn through the stations. Above the first
reading the hole runs straight from the collar with the first reading's direction; below the last reading it runs
straight on with the last direction. A hole without survey readings uses the collar ``azimuth`` and ``dip`` when
given, otherwise it is taken as vertical and reported.

Conventions follow :mod:`minegeo.core.contract`: dip negative downwards, azimuth from grid north, metres.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

ISSUE_COLUMNS = ["hole_id", "level", "check", "message"]


def direction(azimuth, dip) -> np.ndarray:
    """Unit vectors (east, north, up) pointing down the hole for azimuth and dip in degrees (dip negative down)."""
    az, dp = np.radians(np.asarray(azimuth, dtype=float)), np.radians(np.asarray(dip, dtype=float))
    return np.stack([np.cos(dp) * np.sin(az), np.cos(dp) * np.cos(az), np.sin(dp)], axis=-1)


def _arc(v1: np.ndarray, v2: np.ndarray, length: float, t: float = 1.0) -> tuple[np.ndarray, np.ndarray]:
    """Displacement and end direction after a fraction ``t`` of a minimum-curvature segment.

    The segment has ``length`` metres along hole and turns from ``v1`` to ``v2``. The direction at ``t`` is the
    spherical interpolation of the two (constant turn rate along the arc).
    """
    cosb = float(np.clip(np.dot(v1, v2), -1.0, 1.0))
    beta = np.arccos(cosb)
    if beta < 1e-9:
        return v1 * length * t, v1.copy()
    vt = (np.sin((1 - t) * beta) * v1 + np.sin(t * beta) * v2) / np.sin(beta)
    b = beta * t
    rf = 2.0 / b * np.tan(b / 2.0) if b > 1e-9 else 1.0
    return (length * t) / 2.0 * (v1 + vt) * rf, vt


def stations(collar: pd.DataFrame, survey: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Coordinates of every survey station (plus the collar) for every hole.

    Args:
        collar: contract ``collar`` table (``hole_id, x, y, z, depth``; optional ``azimuth, dip``).
        survey: contract ``survey`` table (``hole_id, depth, azimuth, dip``).

    Returns:
        ``(stations, issues)``; stations has ``hole_id, depth, azimuth, dip, x, y, z`` from depth 0 down, with a
        last station at the end of hole.
    """
    rows, issues = [], []
    surv = survey.sort_values(["hole_id", "depth"])
    groups = {h: g for h, g in surv.groupby("hole_id")}
    for _, c in collar.iterrows():
        h = c["hole_id"]
        g = groups.get(h)
        if g is None or g.empty:
            az = c.get("azimuth", np.nan)
            dp = c.get("dip", np.nan)
            if pd.isna(az) or pd.isna(dp):
                az, dp = 0.0, -90.0
                issues.append({"hole_id": h, "level": "warning", "check": "no_survey",
                               "message": "no survey and no collar azimuth/dip: hole taken as vertical"})
            else:
                issues.append({"hole_id": h, "level": "info", "check": "collar_orientation",
                               "message": f"no survey: collar azimuth {az:g} / dip {dp:g} used for the whole hole"})
            g = pd.DataFrame({"depth": [0.0], "azimuth": [float(az)], "dip": [float(dp)]})
        d = g["depth"].to_numpy(float)
        az = g["azimuth"].to_numpy(float)
        dp = g["dip"].to_numpy(float)
        if d[0] > 0:
            d, az, dp = np.r_[0.0, d], np.r_[az[0], az], np.r_[dp[0], dp]
        eoh = float(c["depth"]) if pd.notna(c.get("depth")) else d[-1]
        if eoh > d[-1]:
            d, az, dp = np.r_[d, eoh], np.r_[az, az[-1]], np.r_[dp, dp[-1]]
        v = direction(az, dp)
        p = np.array([float(c["x"]), float(c["y"]), float(c["z"])])
        for i in range(len(d)):
            if i > 0:
                disp, _ = _arc(v[i - 1], v[i], d[i] - d[i - 1])
                p = p + disp
            rows.append({"hole_id": h, "depth": d[i], "azimuth": az[i], "dip": dp[i], "x": p[0], "y": p[1], "z": p[2]})
    unknown = sorted(set(groups) - set(collar["hole_id"]))
    for h in unknown:
        issues.append({"hole_id": h, "level": "warning", "check": "survey_without_collar",
                       "message": "survey readings for a hole that is not in the collar table; ignored"})
    return pd.DataFrame(rows), pd.DataFrame(issues, columns=ISSUE_COLUMNS)


def locate(stations_df: pd.DataFrame, hole_ids, depths) -> np.ndarray:
    """Coordinates (n x 3: x, y, z) of points at ``depths`` down ``hole_ids``, on the minimum-curvature trace.

    Points of holes missing from ``stations_df`` get NaN.
    """
    hole_ids = np.asarray(hole_ids, dtype=object)
    depths = np.asarray(depths, dtype=float)
    out = np.full((len(depths), 3), np.nan)
    st = {h: g for h, g in stations_df.groupby("hole_id")}
    for h in pd.unique(hole_ids):
        g = st.get(h)
        if g is None:
            continue
        d = g["depth"].to_numpy(float)
        v = direction(g["azimuth"].to_numpy(float), g["dip"].to_numpy(float))
        p = g[["x", "y", "z"]].to_numpy(float)
        idx = np.flatnonzero(hole_ids == h)
        for k in idx:
            q = depths[k]
            if np.isnan(q):
                continue
            i = int(np.clip(np.searchsorted(d, q, side="right") - 1, 0, len(d) - 1))
            if i >= len(d) - 1:                      # at or beyond the last station: straight on
                out[k] = p[-1] + v[-1] * (q - d[-1])
                continue
            seg = d[i + 1] - d[i]
            disp, _ = _arc(v[i], v[i + 1], seg, (q - d[i]) / seg if seg > 0 else 0.0)
            out[k] = p[i] + disp
    return out


def add_xyz(intervals: pd.DataFrame, collar: pd.DataFrame, survey: pd.DataFrame,
            ends: bool = False) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Add the mid-point coordinates (``x, y, z``) of each interval; with ``ends`` also ``x_from ... z_to``.

    Returns:
        ``(intervals with coordinates, desurvey issues)``.
    """
    st, issues = stations(collar, survey)
    out = intervals.copy()
    mid = (out["from_m"].astype(float) + out["to_m"].astype(float)) / 2.0
    xyz = locate(st, out["hole_id"], mid)
    out["x"], out["y"], out["z"] = xyz[:, 0], xyz[:, 1], xyz[:, 2]
    if ends:
        for tag, col in (("from", "from_m"), ("to", "to_m")):
            e = locate(st, out["hole_id"], out[col].astype(float))
            out[f"x_{tag}"], out[f"y_{tag}"], out[f"z_{tag}"] = e[:, 0], e[:, 1], e[:, 2]
    missing = sorted(set(out["hole_id"]) - set(collar["hole_id"]))
    if missing:
        extra = pd.DataFrame([{"hole_id": h, "level": "error", "check": "unknown_hole",
                               "message": "interval hole is not in the collar table; no coordinates"} for h in missing])
        issues = pd.concat([issues, extra], ignore_index=True)
    return out, issues
