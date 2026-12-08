"""Reconciliation factors, mass-weighted stage totals and a metal waterfall.

Input is one long table of parcels: a period, a stage name (``reserve_model``, ``gc_model``, ``mined``, ``mill``
... any names), dry tonnes and one column per grade. Grade units are given explicitly, e.g. ``{"Au": "g/t"}``.

Definitions, for a factor ``actual / reference`` on the same period and grade unit:

- tonnage factor = actual dry tonnes / reference dry tonnes
- grade factor   = actual mass-weighted grade / reference mass-weighted grade
- metal factor   = actual contained metal / reference contained metal (= tonnage factor x grade factor)

A zero or missing denominator gives NaN with a status, never infinity. Parcels with a missing grade are left out
of that grade's metal and reported as incomplete coverage instead of being counted as zero grade.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import numpy as np
import pandas as pd

from minegeo.core.units import check_unit, contained_metal, grade_from_metal, metal_unit

ALL_PERIODS = "ALL"


def _ratio(num: float, den: float) -> float:
    """``num / den``, NaN when either is missing or the denominator is zero."""
    if pd.isna(num) or pd.isna(den) or den == 0:
        return float("nan")
    return float(num) / float(den)


def factor_values(ref_t: float, ref_grade: float, act_t: float, act_grade: float, unit: str) -> dict:
    """Tonnage, grade and metal factors for one reference / actual pair.

    Args:
        ref_t, act_t: dry tonnes of the reference and the actual stage.
        ref_grade, act_grade: mass-weighted grades, both in ``unit``.
        unit: grade unit (see :mod:`minegeo.core.units`).

    Returns:
        Metals of both stages, the three factors and a ``status`` text (``"ok"`` or why a factor is missing).
    """
    ref_m = float(contained_metal(ref_t, ref_grade, unit))
    act_m = float(contained_metal(act_t, act_grade, unit))
    out = {
        "reference_metal": ref_m,
        "actual_metal": act_m,
        "metal_unit": metal_unit(unit),
        "tonnage_factor": _ratio(act_t, ref_t),
        "grade_factor": _ratio(act_grade, ref_grade),
        "metal_factor": _ratio(act_m, ref_m),
    }
    missing = [k for k in ("tonnage_factor", "grade_factor", "metal_factor") if np.isnan(out[k])]
    out["status"] = "ok" if not missing else "unavailable: " + ", ".join(missing)
    return out


def summarise_stages(table: pd.DataFrame, grades: Mapping[str, str], *, period: str = "period",
                     stage: str = "stage", mass: str = "dry_t", add_total: bool = True) -> pd.DataFrame:
    """Mass-weighted totals per period and stage.

    Args:
        table: one row per parcel with ``period``, ``stage``, ``mass`` and the grade columns.
        grades: ``{grade_column: unit}``.
        period, stage, mass: column names.
        add_total: also return an ``ALL`` period summed over every period.

    Returns:
        One row per period and stage with ``dry_t`` and, per grade, the mass-weighted grade, contained metal,
        tonnes carrying a grade (``<g>_known_t``) and coverage (known / total tonnes).

    Raises:
        KeyError: a named column is missing.
        ValueError: an unknown grade unit or a negative tonnage.
    """
    for col in (period, stage, mass, *grades):
        if col not in table.columns:
            raise KeyError(f"column {col!r} not found")
    for unit in grades.values():
        check_unit(unit)
    t = pd.to_numeric(table[mass], errors="coerce")
    if (t < 0).any():
        raise ValueError("negative dry tonnes in the input")
    work = pd.DataFrame({"period": table[period].astype(str), "stage": table[stage].astype(str), "dry_t": t})
    for g, unit in grades.items():
        grade = pd.to_numeric(table[g], errors="coerce")
        known = t.notna() & grade.notna()
        work[f"{g}_metal"] = np.where(known, contained_metal(t.fillna(0), grade.fillna(0), unit), 0.0)
        work[f"{g}_known_t"] = np.where(known, t, 0.0)
    if add_total:
        work = pd.concat([work, work.assign(period=ALL_PERIODS)], ignore_index=True)
    agg = work.groupby(["period", "stage"], sort=False).sum(min_count=1).reset_index()
    for g, unit in grades.items():
        agg[g] = grade_from_metal(agg[f"{g}_metal"], agg[f"{g}_known_t"], unit)
        agg[f"{g}_coverage"] = np.where(agg["dry_t"] > 0, agg[f"{g}_known_t"] / agg["dry_t"], np.nan)
    return agg


def reconcile(table: pd.DataFrame, grades: Mapping[str, str], factors: Mapping[str, tuple[str, str]], *,
              period: str = "period", stage: str = "stage", mass: str = "dry_t",
              add_total: bool = True) -> pd.DataFrame:
    """Reconciliation factors per period, factor and grade.

    Args:
        table: parcels (see :func:`summarise_stages`).
        grades: ``{grade_column: unit}``.
        factors: ``{name: (actual_stage, reference_stage)}``, e.g. ``{"F1": ("gc_model", "reserve_model")}``.
        period, stage, mass: column names.
        add_total: add the ``ALL`` period.

    Returns:
        One row per period, factor and grade with tonnes, grades, metals, the three factors, the lower of the two
        stages' grade coverage and a status. A stage missing from a period gives ``status`` = unavailable.
    """
    summ = summarise_stages(table, grades, period=period, stage=stage, mass=mass, add_total=add_total)
    rows = []
    for per in summ["period"].unique():
        s = summ[summ["period"] == per].set_index("stage")
        for name, (actual, reference) in factors.items():
            for g, unit in grades.items():
                row = {"period": per, "factor": name, "actual_stage": actual, "reference_stage": reference,
                       "grade": g, "unit": unit}
                if actual not in s.index or reference not in s.index:
                    gone = [x for x in (actual, reference) if x not in s.index]
                    row["status"] = "unavailable: no data for stage " + ", ".join(gone)
                    rows.append(row)
                    continue
                a, r = s.loc[actual], s.loc[reference]
                row.update({"reference_t": r["dry_t"], "actual_t": a["dry_t"],
                            "reference_grade": r[g], "actual_grade": a[g]})
                row.update(factor_values(r["dry_t"], r[g], a["dry_t"], a[g], unit))
                row["coverage"] = min(a[f"{g}_coverage"], r[f"{g}_coverage"])
                if row["status"] == "ok" and row["coverage"] < 1:
                    row["status"] = f"ok, grade known for {row['coverage']:.0%} of tonnes"
                rows.append(row)
    cols = ["period", "factor", "actual_stage", "reference_stage", "grade", "unit", "reference_t", "actual_t",
            "reference_grade", "actual_grade", "reference_metal", "actual_metal", "metal_unit", "tonnage_factor",
            "grade_factor", "metal_factor", "coverage", "status"]
    return pd.DataFrame(rows).reindex(columns=cols)


def waterfall(table: pd.DataFrame, grade: str, unit: str, stages: Sequence[str], *, period: str = "period",
              stage: str = "stage", mass: str = "dry_t", for_period: str = ALL_PERIODS) -> pd.DataFrame:
    """Metal change from stage to stage, split into a tonnage effect and a grade effect.

    For a step from stage ``a`` to stage ``b``: tonnage effect = (T_b - T_a) x G_a and grade effect =
    T_b x (G_b - G_a), both converted to metal units, so the two effects add up exactly to the metal change.

    Args:
        table: parcels (see :func:`summarise_stages`).
        grade, unit: the grade column and its unit.
        stages: stages in value-chain order, e.g. ``["reserve_model", "gc_model", "mined", "mill"]``.
        for_period: period to use; ``"ALL"`` sums only the periods that have every stage in ``stages``, so a
            stage reported in fewer periods does not distort the steps.

    Returns:
        One row per step with the metal at both ends, the two effects, their sum and the periods used.
    """
    used = str(for_period)
    if used == ALL_PERIODS:
        per = table[period].astype(str)
        have = table.assign(_p=per).groupby("_p")[stage].apply(lambda s: set(s.astype(str)))
        complete = sorted(p for p, st in have.items() if set(stages) <= st)
        table = table[per.isin(complete)]
        used = ", ".join(complete) if complete else "none"
    summ = summarise_stages(table, {grade: unit}, period=period, stage=stage, mass=mass)
    s = summ[summ["period"] == str(for_period)].set_index("stage")
    rows: list[dict[str, object]] = []
    for a, b in zip(stages[:-1], stages[1:]):
        if a not in s.index or b not in s.index:
            rows.append({"from_stage": a, "to_stage": b, "status": "unavailable: stage missing"})
            continue
        ta, ga, tb, gb = s.loc[a, "dry_t"], s.loc[a, grade], s.loc[b, "dry_t"], s.loc[b, grade]
        t_eff = float(contained_metal(tb - ta, ga, unit))
        g_eff = float(contained_metal(tb, gb - ga, unit))
        rows.append({"from_stage": a, "to_stage": b,
                     "metal_from": float(contained_metal(ta, ga, unit)),
                     "metal_to": float(contained_metal(tb, gb, unit)),
                     "tonnage_effect": t_eff, "grade_effect": g_eff, "metal_change": t_eff + g_eff,
                     "metal_unit": metal_unit(unit), "periods": used,
                     "status": "ok" if not np.isnan(t_eff + g_eff) else "unavailable: missing grade"})
    return pd.DataFrame(rows)
