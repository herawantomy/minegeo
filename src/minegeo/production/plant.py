"""Plant tables: mill feed as a reconciliation stage, and the metallurgical balance with recoveries.

Recovery of an element into a product = product metal / feed metal x 100. The balance closes when
feed metal = product metal + tailings metal; the difference is reported as a percentage of feed metal.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from minegeo.core.units import contained_metal, metal_unit
from minegeo.production.tables import grade_columns


def mill_stage(feed: pd.DataFrame, freq: str = "M", stage: str = "mill") -> pd.DataFrame:
    """Mill feed rows as reconciliation parcels.

    Args:
        feed: checked ``mill_feed`` rows (``TableCheck.ready``).
        freq: period length for the ``period`` column (pandas period code: ``M`` month, ``W`` week, ``D`` day).
        stage: stage name to give the rows.

    Returns:
        One parcel per feed row with ``period``, ``stage``, ``dry_t`` and the grade columns, ready for
        :func:`minegeo.reconciliation.reconcile` (rows without a grade keep NaN, so coverage is reported).
    """
    grades = list(grade_columns(feed.columns))
    out = pd.DataFrame({"period": feed["date"].dt.to_period(freq).astype(str), "stage": stage,
                        "dry_t": feed["tonnes_dry"].astype(float)})
    for g in grades:
        out[g] = feed[g].astype(float).to_numpy()
    return out


def metallurgical_balance(balance: pd.DataFrame, tolerance_pct: float = 5.0) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Recovery per element and product, and the balance check, for each period.

    Args:
        balance: checked ``met_balance`` rows (``TableCheck.ready``).
        tolerance_pct: largest acceptable difference between feed metal and products plus tailings.

    Returns:
        ``(table, issues)``. ``table`` has one row per period, element and stream (plus a ``balance`` row) with
        tonnes, grade, metal and ``recovery_pct``; on the balance row ``recovery_pct`` is the unaccounted metal as
        % of feed. ``issues`` lists periods outside the tolerance or without a feed grade.
    """
    grades = grade_columns(balance.columns)
    rows, issues = [], []
    for (start, end), g in balance.groupby(["period_start", "period_end"]):
        feed = g[g["stream"] == "Feed"]
        if len(feed) != 1:
            continue
        feed = feed.iloc[0]
        for col, unit in grades.items():
            el = col.split("_")[0]
            if pd.isna(feed[col]):
                issues.append({"period_start": start, "period_end": end, "element": el, "level": "warning",
                               "check": "no_feed_grade", "message": f"no feed grade for {el}; no recovery"})
                continue
            feed_m = float(contained_metal(feed["tonnes_dry"], feed[col], unit))
            accounted = 0.0
            complete = True
            for _, r in g.iterrows():
                m = float(contained_metal(r["tonnes_dry"], r[col], unit)) if pd.notna(r[col]) else np.nan
                if r["stream"] != "Feed":
                    if np.isnan(m):
                        complete = False
                    else:
                        accounted += m
                name = r["product"] if isinstance(r["product"], str) and r["product"] else r["stream"]
                rows.append({"period_start": start, "period_end": end, "element": el, "stream": r["stream"],
                             "product": name, "tonnes_dry": r["tonnes_dry"], "grade": r[col], "grade_unit": unit,
                             "metal": m, "metal_unit": metal_unit(unit),
                             "recovery_pct": m / feed_m * 100 if feed_m > 0 and not np.isnan(m) else np.nan})
            diff = (feed_m - accounted) / feed_m * 100 if feed_m > 0 and complete else np.nan
            rows.append({"period_start": start, "period_end": end, "element": el, "stream": "balance",
                         "product": "feed - (products + tailings)", "tonnes_dry": np.nan, "grade": np.nan,
                         "grade_unit": unit, "metal": feed_m - accounted if complete else np.nan,
                         "metal_unit": metal_unit(unit), "recovery_pct": diff})
            if not complete:
                issues.append({"period_start": start, "period_end": end, "element": el, "level": "warning",
                               "check": "balance_incomplete",
                               "message": f"{el}: a product or tailings grade is missing; the balance is not closed"})
            elif abs(diff) > tolerance_pct:
                issues.append({"period_start": start, "period_end": end, "element": el, "level": "warning",
                               "check": "balance_out_of_tolerance",
                               "message": f"{el}: feed metal and products + tailings differ by {diff:.1f} % "
                                          f"(tolerance {tolerance_pct:g} %)"})
    cols = ["period_start", "period_end", "element", "level", "check", "message"]
    return pd.DataFrame(rows), pd.DataFrame(issues, columns=cols)
