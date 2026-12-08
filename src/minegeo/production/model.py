"""Versioned production model: the block model plus how much of each block has been mined, period by period.

Each survey period adds a column ``mined_<period>`` (part of the block mined in that period, 0-1) and updates
``mined_fraction`` (cumulative, never above 1). Every update is saved as its own file
(``production_model_<period>.csv``) next to a history table, so any earlier state can be reopened and a
reconciliation can always be traced to the model version it used. The mined material of a period becomes the
``mined`` stage parcels for :func:`minegeo.reconciliation.reconcile`.
"""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

import numpy as np
import pandas as pd

from minegeo.core.contract import grade_columns
from minegeo.core.units import contained_metal, grade_from_metal

MINED = "mined_fraction"


def _period_col(period: str) -> str:
    tag = re.sub(r"[^0-9A-Za-z]+", "_", str(period)).strip("_")
    if not tag:
        raise ValueError("give the period a name, e.g. 2026-01 or W1")
    return f"mined_{tag}"


def _tonnes(model: pd.DataFrame, density) -> np.ndarray:
    d = model[density] if isinstance(density, str) and density in model else (
        density if not isinstance(density, str) else 2.7)
    return (model["dx"] * model["dy"] * model["dz"] * d).to_numpy(float)


def start_model(blocks: pd.DataFrame) -> pd.DataFrame:
    """A production model from a block model: nothing mined yet (an existing model is returned as it is)."""
    out = blocks.copy()
    if MINED not in out.columns:
        out[MINED] = 0.0
    return out


def update(model: pd.DataFrame, fraction: np.ndarray, period: str) -> tuple[pd.DataFrame, np.ndarray]:
    """Add one period's mined fraction; the cumulative fraction is capped at 1 (already-mined parts cannot be mined
    twice).

    Returns:
        ``(new model, mined part per block in this period)``.

    Raises:
        ValueError: the period already exists in the model.
    """
    col = _period_col(period)
    out = start_model(model)
    if col in out.columns:
        raise ValueError(f"period {period!r} is already in the production model")
    prev = out[MINED].to_numpy(float)
    inc = np.clip(np.asarray(fraction, float), 0.0, None)
    inc = np.minimum(inc, 1.0 - prev)
    out[col] = inc
    out[MINED] = prev + inc
    return out, inc


def mined_summary(model: pd.DataFrame, period: str, *, density="density", class_col: str | None = "class",
                  stage: str = "mined") -> tuple[pd.DataFrame, pd.DataFrame]:
    """Tonnes and grade mined in a period, per class, and the period's ``mined`` stage parcels for reconciliation.

    Returns:
        ``(summary per class, parcels with period, stage, dry_t and grades)``.
    """
    col = _period_col(period)
    t = _tonnes(model, density) * model[col].to_numpy(float)
    grades = grade_columns(model.columns)
    sel = t > 0
    m = model[sel]
    parcels = pd.DataFrame({"period": str(period), "stage": stage, "dry_t": t[sel]})
    for g in grades:
        parcels[g] = m[g].to_numpy(float)
    has = class_col and class_col in model.columns
    rows = []
    for cls, idx in (m.groupby(class_col).indices.items() if has else [("All", np.arange(len(m)))]):
        tt = t[sel][idx]
        rec = {"period": str(period), "class": cls, "blocks": len(idx), "tonnes": float(tt.sum())}
        for g, unit in grades.items():
            v = m[g].to_numpy(float)[idx]
            ok = ~np.isnan(v)
            metal = float(contained_metal(tt[ok], v[ok], unit).sum())
            rec[g] = float(grade_from_metal(metal, tt[ok].sum(), unit)) if ok.any() else np.nan
        rows.append(rec)
    return pd.DataFrame(rows), parcels


def save_version(model: pd.DataFrame, folder: str | Path, period: str, summary: pd.DataFrame | None = None) -> Path:
    """Save ``production_model_<period>.csv`` and append the period to ``production_history.csv``."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    tag = _period_col(period)[len("mined_"):]
    path = folder / f"production_model_{tag}.csv"
    model.to_csv(path, index=False)
    hist = folder / "production_history.csv"
    row = pd.DataFrame([{"period": str(period), "saved": dt.datetime.now().isoformat(timespec="seconds"),
                         "file": path.name, "blocks_mined": int((model[_period_col(period)] > 0).sum()),
                         "tonnes": float(summary["tonnes"].sum()) if summary is not None and len(summary) else np.nan,
                         "cumulative_mined_blocks": int((model[MINED] > 0.999).sum())}])
    row.to_csv(hist, mode="a", header=not hist.exists(), index=False)
    return path
