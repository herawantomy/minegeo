"""Ore probability for grade control: the chance each block is above the cut-off, and ore / uncertain / waste.

For each cut-off the composites become indicators (1 when the grade reaches the cut-off, else 0) and the
indicators are kriged into the blocks with :func:`minegeo.blockmodel.kriging` (indicator kriging). Far from data
the estimate is less reliable, so it is pulled towards the domain's overall proportion of ore by a confidence
term: ``confidence = 1 - kriging variance / indicator sill`` (0 = no information, 1 = at a composite), and

    P = confidence x P_kriged + (1 - confidence) x proportion

A block is **ore** when P >= the required probability, **waste** when P <= 1 - required, otherwise
**uncertain** (more grade-control sampling or a geologist's call). Probabilities are computed for a list of
cut-offs so the app can move the cut-off slider without recomputing.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd

from minegeo.blockmodel.kriging import Structure, Variogram, kriging

ORE, UNCERTAIN, WASTE, UNESTIMATED = "Ore", "Uncertain", "Waste", "Unestimated"


def indicator_variogram(ranges: Sequence[float], nugget_fraction: float = 0.2, azimuth: float = 0.0,
                        dip: float = 0.0, rake: float = 0.0) -> Variogram:
    """A standardised spherical indicator variogram (sill 1) with the given major/semi/minor ranges."""
    nug = float(np.clip(nugget_fraction, 0.0, 0.95))
    return Variogram(nug, [Structure("sph", 1.0 - nug, tuple(float(r) for r in ranges))], azimuth, dip, rake)


def ore_probability(blocks: pd.DataFrame, samples: pd.DataFrame, grade: str, cutoffs: Sequence[float],
                    model: Variogram, *, search_factor: float = 1.0, max_samples: int = 16,
                    min_samples: int = 4, by_domain: bool = True) -> pd.DataFrame:
    """Probability of reaching each cut-off, per block.

    Args:
        blocks: block table with ``x, y, z, dx, dy, dz`` (and ``domain``).
        samples: composites with ``x, y, z``, the grade column (and ``domain``).
        grade: grade column, e.g. ``Au_gpt``.
        cutoffs: cut-off grades.
        model: indicator variogram (standardised, sill 1; see :func:`indicator_variogram`).
        search_factor, max_samples, min_samples, by_domain: as for :func:`minegeo.blockmodel.kriging`.

    Returns:
        A copy of ``blocks`` with ``P_<cut-off>`` columns (0-1; NaN where the block could not be estimated) and
        ``proportion_<cut-off>`` (the overall proportion used far from data).
    """
    smp = samples.dropna(subset=[grade, "x", "y", "z"])
    out = blocks.copy()
    use_dom = by_domain and "domain" in blocks.columns and "domain" in smp.columns
    for c in cutoffs:
        tag = f"{c:g}"
        ind = smp.assign(_ind=(smp[grade] >= c).astype(float))
        if use_dom:
            prop = ind.groupby("domain")["_ind"].mean()
            p0 = blocks["domain"].map(prop).astype(float).to_numpy()
        else:
            p0 = np.full(len(blocks), ind["_ind"].mean())
        # indicator column named like a grade so the kriging function picks it up
        k = kriging(blocks, ind.rename(columns={"_ind": "I_pct"})[["x", "y", "z", "I_pct"] +
                                                                  (["domain"] if use_dom else [])],
                    model, grades=["I_pct"], search_factor=search_factor, max_samples=max_samples,
                    min_samples=min_samples, by_domain=use_dom)
        pk = np.clip(k["I_pct"].to_numpy(float), 0.0, 1.0)
        conf = np.clip(1.0 - k["kv"].to_numpy(float) / model.sill, 0.0, 1.0)
        p = conf * pk + (1.0 - conf) * p0
        out[f"P_{tag}"] = np.where(np.isnan(pk), np.nan, p)
        out[f"proportion_{tag}"] = p0
    return out


def classify_probability(prob: pd.Series, required: float) -> pd.Series:
    """Ore / uncertain / waste from probabilities and the required probability (0.5-1)."""
    if not 0.5 <= required <= 1.0:
        raise ValueError("the required probability must be between 0.5 and 1")
    p = prob.astype(float)
    out = pd.Series(UNCERTAIN, index=prob.index, dtype=object)
    out[p >= required] = ORE
    out[p <= 1 - required] = WASTE
    out[p.isna()] = UNESTIMATED
    return out


def slider_data(prob: pd.DataFrame, grade: str, cutoffs: Sequence[float], density: float | str = "density",
                bench_size: float | None = None) -> dict:
    """Compact data for the app's probability page: one plan grid per bench with P for every cut-off.

    Returns:
        ``{"grade", "cutoffs", "benches": [{"z", "blocks": [[x, y, tonnes, grade, P_c1, P_c2, ...], ...]}],
        "dx", "dy"}``.
    """
    t = prob["dx"] * prob["dy"] * prob["dz"] * (prob[density] if isinstance(density, str) and density in prob
                                                else (density if not isinstance(density, str) else 2.7))
    cols = [f"P_{c:g}" for c in cutoffs]
    data = {"grade": grade, "cutoffs": [float(c) for c in cutoffs], "dx": float(prob["dx"].iloc[0]),
            "dy": float(prob["dy"].iloc[0]), "benches": []}
    z = prob["z"].round(3)
    for zz in sorted(z.unique(), reverse=True):
        g = prob[z == zz]
        tt = t[z == zz]
        rows = []
        for (_, r), ton in zip(g.iterrows(), tt):
            vals = [None if pd.isna(r[c]) else round(float(r[c]), 3) for c in cols]
            gv = None if (grade not in g.columns or pd.isna(r[grade])) else round(float(r[grade]), 3)
            rows.append([round(float(r["x"]), 2), round(float(r["y"]), 2), round(float(ton), 1), gv] + vals)
        data["benches"].append({"z": float(zz), "blocks": rows})
    return data
