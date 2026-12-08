"""Stockpile ledger: running tonnes and mass-weighted grade per stockpile.

Rules, applied in date order (then file order) per stockpile:

- ``IN`` adds tonnes and their metal. An addition without a grade makes that element's stockpile grade unknown
  (NaN) from then on, rather than diluting it with zero.
- ``OUT`` removes tonnes at the current average grade; the row gets that grade, so reclaimed material carries a
  grade into the mill feed. Taking more than the balance is flagged and the balance goes negative.
- ``ADJUST`` adds (or, if negative, removes) tonnes at the current grade, or at its own grade if one is given.
- ``SURVEY`` sets the balance to the surveyed tonnes, keeps the grade and reports the difference.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from minegeo.core.units import contained_metal, grade_from_metal
from minegeo.production.tables import grade_columns


def run_ledger(moves: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Run the ledger over checked stockpile movements.

    Args:
        moves: checked ``stockpile`` rows (``TableCheck.ready``), with ``row``, ``date``, ``stockpile_id``,
            ``movement``, ``tonnes_dry`` and grade columns.

    Returns:
        ``(ledger, issues)``. ``ledger`` has one row per movement with the tonnes change, the grade applied, the
        balance after the movement and its grade, and ``survey_difference_t`` on SURVEY rows.
    """
    grades = grade_columns(moves.columns)
    out, issues = [], []
    order = moves.sort_values(["stockpile_id", "date", "row"], kind="stable")
    for sp, g in order.groupby("stockpile_id", sort=True):
        tonnes = 0.0
        metal = {c: 0.0 for c in grades}
        for _, r in g.iterrows():
            mv, t = r["movement"], float(r["tonnes_dry"])
            current = {c: float(grade_from_metal(metal[c], tonnes, u)) if tonnes > 0 else np.nan
                       for c, u in grades.items()}
            rec = {"row": r["row"], "date": r["date"], "stockpile_id": sp, "movement": mv,
                   "counterpart_id": r.get("counterpart_id"), "change_t": np.nan, "survey_difference_t": np.nan}
            applied = {}
            if mv == "IN" or (mv == "ADJUST" and t > 0 and any(pd.notna(r[c]) for c in grades)):
                rec["change_t"] = t
                for c, u in grades.items():
                    applied[c] = r[c]
                    metal[c] += float(contained_metal(t, r[c], u)) if pd.notna(r[c]) else np.nan
                tonnes += t
            elif mv in ("OUT", "ADJUST"):
                take = t if mv == "OUT" else -t
                if take > tonnes + 1e-9:
                    issues.append({"row": r["row"], "stockpile_id": sp, "level": "warning", "check": "overdrawn",
                                   "message": f"{take:g} t taken from {sp} holding {tonnes:.1f} t; balance goes "
                                              "negative - check for a missing IN row"})
                rec["change_t"] = -take
                for c, u in grades.items():
                    applied[c] = current[c]
                    metal[c] -= float(contained_metal(take, current[c], u)) if tonnes > 0 else 0.0
                tonnes -= take
            elif mv == "SURVEY":
                rec["survey_difference_t"] = t - tonnes
                rec["change_t"] = t - tonnes
                for c, u in grades.items():
                    applied[c] = current[c]
                    metal[c] = float(contained_metal(t, current[c], u)) if tonnes > 0 else np.nan
                if tonnes > 0 and abs(t - tonnes) / tonnes > 0.05:
                    issues.append({"row": r["row"], "stockpile_id": sp, "level": "warning",
                                   "check": "survey_difference",
                                   "message": f"survey {t:.1f} t vs ledger {tonnes:.1f} t "
                                              f"({(t - tonnes) / tonnes * 100:+.1f} %)"})
                tonnes = t
            rec["balance_t"] = tonnes
            for c, u in grades.items():
                rec[f"{c}_applied"] = applied.get(c, np.nan)
                rec[f"{c}_balance"] = float(grade_from_metal(metal[c], tonnes, u)) if tonnes > 0 else np.nan
            out.append(rec)
    return pd.DataFrame(out), pd.DataFrame(issues, columns=["row", "stockpile_id", "level", "check", "message"])
