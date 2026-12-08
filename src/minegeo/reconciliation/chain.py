"""The reconciliation chain for one period, built from MineGeo's own stages.

For the volume mined between two surveys, MineGeo takes the ore (by one rule, e.g. ``Au_gpt >= 1``) that each
block model predicted - the resource model and the grade-control model - and compares it with what was mined and
what the mill received:

- **F1** = grade-control model / resource model (how good was the resource model in this volume)
- **F2** = mill / grade-control model (dilution, ore loss and sampling at the mine and plant)
- **F3** = mill / resource model (F1 x F2)
- **MCF** = mined / grade-control model, when mined parcels are given (e.g. from the production model)

Each stage is a set of parcels (``period, stage, dry_t`` and grades) so :func:`reconcile` and :func:`waterfall`
do the arithmetic. Unknown grades stay unknown, never zero.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from minegeo.core.contract import grade_columns
from minegeo.reconciliation.factors import reconcile, waterfall


def model_stage(blocks: pd.DataFrame, fraction: np.ndarray, ore: np.ndarray, stage: str, period: str,
                density: float | str = "density") -> pd.DataFrame:
    """Ore parcels of one block model inside the mined volume (tonnes x mined fraction)."""
    d = blocks[density] if isinstance(density, str) and density in blocks else (
        density if not isinstance(density, str) else 2.7)
    t = (blocks["dx"] * blocks["dy"] * blocks["dz"] * d).to_numpy(float) * np.asarray(fraction, float)
    sel = (t > 0) & np.asarray(ore, bool)
    out = pd.DataFrame({"period": str(period), "stage": stage, "dry_t": t[sel]})
    for g in grade_columns(blocks.columns):
        out[g] = blocks[g].to_numpy(float)[sel]
    return out


def reconcile_period(resource: pd.DataFrame, gc: pd.DataFrame, before: pd.DataFrame, after: pd.DataFrame,
                     period: str, ore_rule: str, *, mill: pd.DataFrame | None = None,
                     mined: pd.DataFrame | None = None, partial: bool = True,
                     subdivisions: int = 4) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, pd.DataFrame]]:
    """Stages, factors and metal waterfalls for one period.

    Args:
        resource, gc: resource and grade-control block models (contract ``block`` tables with grades).
        before, after: survey surfaces (regular ``x, y, z`` grids, see :func:`minegeo.survey.read_surface`).
        period: period name written on every parcel.
        ore_rule: pandas expression for an ore block, e.g. ``"Au_gpt >= 1"`` (evaluated on each model).
        mill: mill parcels (e.g. :func:`minegeo.production.mill_stage`), any period values are replaced by
            ``period``.
        mined: mined parcels (e.g. from :func:`minegeo.production.mined_summary`).
        partial, subdivisions: partial-block depletion settings.

    Returns:
        ``(stages, factors, waterfalls)``; waterfalls per grade over the stages present.

    Raises:
        ValueError: the ore rule cannot be evaluated on a model, or the models share no grade column.
    """
    from minegeo.survey import deplete_between_surfaces, deplete_fraction

    parts = []
    for name, bm in (("resource_model", resource), ("gc_model", gc)):
        try:
            ore = bm.eval(ore_rule).to_numpy(bool)
        except Exception as exc:  # noqa: BLE001 - reported in plain words
            raise ValueError(f"the ore rule '{ore_rule}' could not be used on the {name}: {exc}") from exc
        frac = deplete_fraction(bm, before, after, subdivisions) if partial else \
            deplete_between_surfaces(bm, before, after).astype(float)
        parts.append(model_stage(bm, frac, ore, name, period))
    for name, extra in (("mined", mined), ("mill", mill)):
        if extra is not None and len(extra):
            parts.append(extra.assign(period=str(period), stage=name))
    stages = pd.concat(parts, ignore_index=True)
    common = set(grade_columns(resource.columns)) & set(grade_columns(gc.columns))
    grades = {g: u for g, u in grade_columns(stages.columns).items() if g in common}
    if not grades:
        raise ValueError("the resource and grade-control models share no grade column")
    present = set(stages["stage"])
    factors = {"F1": ("gc_model", "resource_model")}
    if "mill" in present:
        factors.update(F2=("mill", "gc_model"), F3=("mill", "resource_model"))
    if "mined" in present:
        factors["MCF"] = ("mined", "gc_model")
    res = reconcile(stages, grades, factors, add_total=False)
    order = [s for s in ("resource_model", "gc_model", "mined", "mill") if s in present]
    falls = {g: waterfall(stages, g, u, order, for_period=str(period)) for g, u in grades.items()}
    return stages, res, falls
