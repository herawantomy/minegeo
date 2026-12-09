"""Down-hole compositing to a fixed length, length-weighted, breaking at domain changes.

Each hole is cut into runs of one domain (or one run if there is no ``domain`` column). Each run is cut into
composites of about ``length`` metres. How the end of a run is handled is set by ``residual``:

- ``equal`` (default): the run is divided into a whole number of equal composites as close to ``length`` as
  possible, so there is no short end piece.
- ``keep``: full-length composites from the top and a short last composite.
- ``drop``: as ``keep``, but the short last composite is dropped when it is under ``min_coverage`` x ``length``.

Grades are length-weighted over the sampled length that carries that grade; unsampled length and missing grades
are not counted as zero. A composite whose known length for a grade is under ``min_coverage`` of its length gets
NaN for that grade and is reported.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from minegeo.core.contract import grade_columns

ISSUE_COLUMNS = ["hole_id", "from_m", "to_m", "level", "check", "message"]


def _runs(h: pd.DataFrame, by_domain: bool):
    """Consecutive intervals of one domain: list of (domain, sub-frame)."""
    if not by_domain or "domain" not in h.columns:
        return [(None, h)]
    dom = h["domain"].astype(object).where(h["domain"].notna(), None)
    change = (dom != dom.shift()).cumsum()
    return [(g["domain"].iloc[0], g) for _, g in h.groupby(change, sort=False)]


def _cuts(start: float, end: float, length: float, residual: str, min_coverage: float) -> list[tuple[float, float]]:
    span = end - start
    if span <= 0:
        return []
    if residual == "equal":
        n = max(1, int(round(span / length)))
        edges = np.linspace(start, end, n + 1)
        return list(zip(edges[:-1], edges[1:]))
    edges = list(np.arange(start, end, length)) + [end]
    cuts = [(a, b) for a, b in zip(edges[:-1], edges[1:]) if b - a > 1e-9]
    if residual == "drop" and cuts and (cuts[-1][1] - cuts[-1][0]) < min_coverage * length and len(cuts) > 1:
        cuts = cuts[:-1]
    return cuts


def composite(intervals: pd.DataFrame, length: float, *, by_domain: bool = True, residual: str = "equal",
              min_coverage: float = 0.5) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Composite sample intervals.

    Args:
        intervals: contract ``interval`` table with grade columns (``Au_gpt`` ...) and optional ``domain``.
        length: target composite length in metres.
        by_domain: break composites where ``domain`` changes.
        residual: ``equal``, ``keep`` or ``drop`` (see module notes).
        min_coverage: smallest fraction of a composite that must carry a grade for that grade to be reported.

    Returns:
        ``(composites, issues)``. Composites have ``hole_id, from_m, to_m, length, domain, n_samples, coverage``
        (sampled length / composite length) and one column per grade.

    Raises:
        ValueError: missing hole_id/from_m/to_m, non-positive length, unknown residual mode or a coverage outside
            0-1. Overlapping and inverted intervals are reported as ``error`` issues, not raised.
    """
    if length <= 0:
        raise ValueError("composite length must be positive")
    if residual not in ("equal", "keep", "drop"):
        raise ValueError("residual must be 'equal', 'keep' or 'drop'")
    if not 0 <= min_coverage <= 1:
        raise ValueError("min_coverage must be between 0 and 1")
    missing = [c for c in ("hole_id", "from_m", "to_m") if c not in intervals.columns]
    if missing:
        raise ValueError(f"the interval table needs column(s) {', '.join(missing)}")
    grades = list(grade_columns(intervals.columns))
    extra = ["density"] if "density" in intervals.columns else []      # carried along, no coverage rule
    df = intervals.copy()
    df["from_m"] = pd.to_numeric(df["from_m"], errors="coerce")
    df["to_m"] = pd.to_numeric(df["to_m"], errors="coerce")
    for g in grades + extra:
        df[g] = pd.to_numeric(df[g], errors="coerce")

    rows: list[dict] = []
    issues: list[dict] = []
    bad = ~(df["to_m"] > df["from_m"])
    for _, r in df[bad].iterrows():
        issues.append({"hole_id": r["hole_id"], "from_m": r["from_m"], "to_m": r["to_m"], "level": "error",
                       "check": "bad_interval", "message": "from_m/to_m empty or to_m not after from_m; left out"})
    df = df[~bad].sort_values(["hole_id", "from_m"], kind="stable")
    prev_to = df.groupby("hole_id", sort=False)["to_m"].shift()
    for (_, r), pt in zip(df.iterrows(), prev_to):
        if pd.notna(pt) and r["from_m"] < pt - 1e-6:
            issues.append({"hole_id": r["hole_id"], "from_m": r["from_m"], "to_m": r["to_m"], "level": "error",
                           "check": "overlap", "message": f"starts at {r['from_m']:g} m, before the previous "
                           f"interval ends ({pt:g} m): the overlap is counted twice - fix the samples first"})

    for hole, h in df.groupby("hole_id", sort=False):
        for dom, run in _runs(h, by_domain):
            f, t = run["from_m"].to_numpy(), run["to_m"].to_numpy()
            gv = {g: run[g].to_numpy(float) for g in grades + extra}
            for a, b in _cuts(f.min(), t.max(), length, residual, min_coverage):
                ov = np.clip(np.minimum(t, b) - np.maximum(f, a), 0.0, None)
                clen = b - a
                rec = {"hole_id": hole, "from_m": a, "to_m": b, "length": clen, "domain": dom,
                       "n_samples": int((ov > 1e-9).sum()), "coverage": float(ov.sum() / clen)}
                for g in grades:
                    known = ov * ~np.isnan(gv[g])
                    kl = known.sum()
                    if kl < min_coverage * clen - 1e-9:
                        rec[g] = np.nan
                        if ov.sum() > 0:
                            issues.append({"hole_id": hole, "from_m": a, "to_m": b, "level": "warning",
                                           "check": "low_coverage",
                                           "message": f"{g}: only {kl:.2f} of {clen:.2f} m has a grade; left empty"})
                    else:
                        rec[g] = float(np.nansum(gv[g] * known) / kl)
                for g in extra:
                    known = ov * ~np.isnan(gv[g])
                    rec[g] = float(np.nansum(gv[g] * known) / known.sum()) if known.sum() > 0 else np.nan
                rows.append(rec)
    cols = ["hole_id", "from_m", "to_m", "length", "domain", "n_samples", "coverage", *grades, *extra]
    comps = pd.DataFrame(rows, columns=cols)
    if not by_domain or "domain" not in intervals.columns:
        comps = comps.drop(columns="domain")
    return comps, pd.DataFrame(issues, columns=ISSUE_COLUMNS)


def length_check(intervals: pd.DataFrame, comps: pd.DataFrame, grade: str) -> dict:
    """Sampled length and length x grade before and after compositing (they should match when nothing is dropped).

    Returns:
        ``{"length_in", "length_out", "metal_in", "metal_out"}`` (metal = sum of length x grade over known grades).
    """
    li = (intervals["to_m"] - intervals["from_m"]).astype(float)
    g_in = pd.to_numeric(intervals[grade], errors="coerce")
    sampled_out = comps["length"] * comps["coverage"]
    return {"length_in": float(li.sum()), "length_out": float(sampled_out.sum()),
            "metal_in": float((li * g_in).sum(skipna=True)),
            "metal_out": float((comps["length"] * comps["coverage"] * comps[grade]).sum(skipna=True))}
