"""Cut-off classes and metal equivalents for blocks (decision A1).

Two ways to decide a block's class:

- ``any``: the block is in a class when any grade reaches that class's cut-off for that grade, e.g. ore when
  Au >= 1 g/t or Cu >= 1 % or Zn >= 1 % (the MineGeo defaults).
- ``equivalent``: one metal-equivalent grade (e.g. CuEq) is compared with one cut-off per class.

A metal equivalent converts every grade to the base metal by net value: price x recovery x payable per unit of
grade. Prices, recoveries and payables are inputs, never fixed in the code. A block with no estimated grade is
``Unestimated``, never waste.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import numpy as np
import pandas as pd

from minegeo.core.contract import grade_columns
from minegeo.core.units import GRAMS_PER_TROY_OZ, contained_metal, grade_from_metal, metal_unit

DEFAULT_ORE = {"Au_gpt": 1.0, "Cu_pct": 1.0, "Zn_pct": 1.0}
DEFAULT_MINERALISED = {"Au_gpt": 0.1, "Cu_pct": 0.1, "Zn_pct": 0.3}
UNESTIMATED, WASTE = "Unestimated", "Waste"


def net_value_per_unit(column: str, price: float, recovery: float = 1.0, payable: float = 1.0) -> float:
    """Net value (price units per tonne of rock) of one unit of grade in ``column``.

    Prices: per troy ounce for g/t, ppm and ppb grades (precious metals); per tonne of metal for % grades.

    Raises:
        ValueError: the column is not a grade column.
    """
    units = grade_columns([column])
    if not units:
        raise ValueError(f"{column!r} is not a grade column such as Au_gpt or Cu_pct")
    unit = units[column]
    per_unit = price / GRAMS_PER_TROY_OZ * {"g/t": 1.0, "ppm": 1.0, "ppb": 0.001}[unit] if unit != "%" \
        else price / 100.0
    return per_unit * recovery * payable


def equivalent_factors(base: str, prices: Mapping[str, float], recoveries: Mapping[str, float] | None = None,
                       payables: Mapping[str, float] | None = None) -> dict[str, float]:
    """Factors that turn each grade into the base metal: ``eq = sum(factor x grade)``; the base factor is 1.

    Args:
        base: base grade column, e.g. ``Cu_pct``.
        prices, recoveries, payables: per grade column (missing recovery or payable = 1).

    Raises:
        KeyError: no price for the base column.
    """
    recoveries, payables = dict(recoveries or {}), dict(payables or {})
    if base not in prices:
        raise KeyError(f"no price given for the base grade {base!r}")
    v = {c: net_value_per_unit(c, p, recoveries.get(c, 1.0), payables.get(c, 1.0)) for c, p in prices.items()}
    return {c: v[c] / v[base] for c in v}


def metal_equivalent(blocks: pd.DataFrame, factors: Mapping[str, float]) -> pd.Series:
    """Metal-equivalent grade; NaN when any grade in ``factors`` is missing (an unknown grade is not zero)."""
    parts = [blocks[c].astype(float) * f for c, f in factors.items()]
    return pd.concat(parts, axis=1).sum(axis=1, min_count=len(parts))


def classify(blocks: pd.DataFrame, classes: Sequence[tuple[str, Mapping[str, float] | float]], *,
             mode: str = "any", column: str | None = None) -> pd.Series:
    """Class of every block.

    Args:
        blocks: block table with the grade columns (and ``column`` in equivalent mode).
        classes: from highest to lowest, ``(name, {grade: cut-off})`` in ``any`` mode or ``(name, cut-off)`` in
            ``equivalent`` mode. Blocks below every class are ``Waste``. In ``any`` mode, cut-offs for grades the
            blocks do not carry are skipped.
        mode: ``any`` or ``equivalent``.
        column: the equivalent grade column (``equivalent`` mode).

    Raises:
        ValueError: unknown mode, or equivalent mode without ``column``.
    """
    if mode not in ("any", "equivalent"):
        raise ValueError("mode must be 'any' or 'equivalent'")
    out = pd.Series(WASTE, index=blocks.index, dtype=object)
    done = pd.Series(False, index=blocks.index)
    if mode == "equivalent":
        if not column:
            raise ValueError("equivalent mode needs the equivalent grade column")
        g = blocks[column].astype(float)
        for name, cut in classes:
            hit = ~done & (g >= float(cut))
            out[hit], done = name, done | hit
        out[g.isna()] = UNESTIMATED
        return out
    used = sorted({c for _, cuts in classes for c in cuts if c in blocks.columns})
    if not used:
        raise ValueError("none of the cut-off grades is a column of the block file")
    for name, cuts in classes:
        hit = pd.Series(False, index=blocks.index)
        for c, cut in cuts.items():
            if c not in blocks.columns:
                continue                      # a grade the model does not carry cannot make a block ore
            hit |= blocks[c].astype(float) >= float(cut)
        hit &= ~done
        out[hit], done = name, done | hit
    out[blocks[used].astype(float).isna().all(axis=1)] = UNESTIMATED
    return out


def class_summary(blocks: pd.DataFrame, class_col: str = "class", density: float | str = "density") -> pd.DataFrame:
    """Tonnes, mass-weighted grades and contained metal per class.

    Args:
        blocks: blocks with ``dx, dy, dz``, grade columns and the class column.
        density: a column name, or one density (t/m3) for every block.
    """
    t = blocks["dx"] * blocks["dy"] * blocks["dz"] * (blocks[density] if isinstance(density, str) else density)
    grades = grade_columns(blocks.columns)
    rows = []
    for cls, g in blocks.assign(_t=t).groupby(class_col, sort=False):
        rec = {"class": cls, "blocks": len(g), "tonnes": float(g["_t"].sum())}
        for col, unit in grades.items():
            ok = g[col].notna()
            m = float(contained_metal(g.loc[ok, "_t"], g.loc[ok, col], unit).sum())
            rec[col] = float(grade_from_metal(m, g.loc[ok, "_t"].sum(), unit)) if ok.any() else np.nan
            rec[f"{col.split('_')[0]}_metal_{metal_unit(unit)}"] = m
        rows.append(rec)
    return pd.DataFrame(rows)
