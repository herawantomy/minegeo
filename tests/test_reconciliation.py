import math

import numpy as np
import pandas as pd
import pytest

from minegeo.core.units import contained_metal, grams_to_troy_oz
from minegeo.reconciliation import factor_values, reconcile, summarise_stages, waterfall


@pytest.mark.parametrize("ref_t,ref_g,act_t,act_g,tf,gf,mf,act_metal", [
    (100, 0.3, 90, 0.2, 0.9, 0.66666667, 0.6, 0.18),
    (107, 0.4, 98, 0.3, 0.91588785, 0.75, 0.68691589, 0.294),
    (114, 0.5, 106, 0.4, 0.92982456, 0.8, 0.74385965, 0.424),
    (772, 0.7, 858, 0.3, 1.11139896, 0.42857143, 0.47631384, 2.574),
    (793, 1.0, 882, 0.6, 1.11223203, 0.6, 0.66733922, 5.292),
])
def test_factor_values_percent(ref_t, ref_g, act_t, act_g, tf, gf, mf, act_metal):
    f = factor_values(ref_t, ref_g, act_t, act_g, "%")
    assert f["tonnage_factor"] == pytest.approx(tf, abs=1e-8)
    assert f["grade_factor"] == pytest.approx(gf, abs=1e-8)
    assert f["metal_factor"] == pytest.approx(mf, abs=1e-8)
    assert f["actual_metal"] == pytest.approx(act_metal, abs=1e-9)
    assert f["metal_factor"] == pytest.approx(f["tonnage_factor"] * f["grade_factor"], rel=1e-12)
    assert f["metal_unit"] == "t" and f["status"] == "ok"


def test_zero_or_missing_denominator_is_unavailable():
    f = factor_values(0, 1.0, 50, 1.0, "g/t")
    assert math.isnan(f["tonnage_factor"]) and math.isnan(f["metal_factor"])
    assert f["status"].startswith("unavailable")
    f = factor_values(100, float("nan"), 50, 1.0, "g/t")
    assert math.isnan(f["grade_factor"])


@pytest.mark.parametrize("t,g,metal", [(25, 0, 0.0), (42, 0.05, 0.021)])
def test_metal_percent(t, g, metal):
    assert float(contained_metal(t, g, "%")) == pytest.approx(metal)


@pytest.mark.parametrize("t,g,grams,oz", [(30, 0, 0.0, 0.0), (43, 0.1, 4.3, 0.13824821), (56, 0.2, 11.2, 0.36008836)])
def test_metal_gold(t, g, grams, oz):
    m = float(contained_metal(t, g, "g/t"))
    assert m == pytest.approx(grams)
    assert float(grams_to_troy_oz(m)) == pytest.approx(oz, abs=1e-8)


def test_unknown_unit_rejected():
    with pytest.raises(ValueError):
        contained_metal(1, 1, "oz/t")


def parcels():
    return pd.DataFrame({
        "period": ["2026-01", "2026-01", "2026-01", "2026-01", "2026-02", "2026-02"],
        "stage": ["reserve", "gc", "gc", "mill", "reserve", "gc"],
        "dry_t": [1000, 400, 700, 1050, 800, 900],
        "Au": [2.0, 2.5, 1.8, 1.9, 2.2, 2.0],
    })


def test_mass_weighted_grade_and_row_order():
    s = summarise_stages(parcels(), {"Au": "g/t"})
    gc = s[(s.period == "2026-01") & (s.stage == "gc")].iloc[0]
    assert gc.dry_t == 1100
    assert gc.Au == pytest.approx((400 * 2.5 + 700 * 1.8) / 1100)
    s2 = summarise_stages(parcels().iloc[::-1], {"Au": "g/t"})
    a = s.set_index(["period", "stage"]).sort_index()
    b = s2.set_index(["period", "stage"]).sort_index()
    pd.testing.assert_frame_equal(a, b)


def test_two_parcel_weighted_grade():
    df = pd.DataFrame({"period": ["p", "p"], "stage": ["s", "s"], "dry_t": [7, 11], "Au": [0.0, 0.4]})
    s = summarise_stages(df, {"Au": "g/t"}, add_total=False).iloc[0]
    assert s.dry_t == 18 and s.Au_metal == pytest.approx(4.4) and s.Au == pytest.approx(0.24444444)


def test_reconcile_factors_and_missing_stage():
    r = reconcile(parcels(), {"Au": "g/t"}, {"F1": ("gc", "reserve"), "F2": ("mill", "gc")})
    f1 = r[(r.period == "2026-01") & (r.factor == "F1")].iloc[0]
    assert f1.tonnage_factor == pytest.approx(1.1)
    assert f1.metal_factor == pytest.approx(f1.tonnage_factor * f1.grade_factor)
    f2_feb = r[(r.period == "2026-02") & (r.factor == "F2")].iloc[0]
    assert f2_feb.status.startswith("unavailable") and "mill" in f2_feb.status
    total = r[(r.period == "ALL") & (r.factor == "F1")].iloc[0]
    assert total.reference_t == 1800 and total.actual_t == 2000


def test_unknown_grade_is_not_zero():
    df = pd.DataFrame({"period": ["p"] * 3, "stage": ["a", "a", "b"], "dry_t": [100, 100, 200],
                       "Au": [2.0, np.nan, 2.0]})
    s = summarise_stages(df, {"Au": "g/t"}, add_total=False).set_index("stage")
    assert s.loc["a", "Au"] == pytest.approx(2.0)          # not 1.0
    assert s.loc["a", "Au_coverage"] == pytest.approx(0.5)
    r = reconcile(df, {"Au": "g/t"}, {"F": ("b", "a")}, add_total=False).iloc[0]
    assert "50%" in r.status


def test_waterfall_effects_add_up():
    w = waterfall(parcels(), "Au", "g/t", ["reserve", "gc", "mill"], for_period="2026-01")
    for _, row in w.iterrows():
        assert row.tonnage_effect + row.grade_effect == pytest.approx(row.metal_to - row.metal_from)
    assert list(w.from_stage) == ["reserve", "gc"]


def test_waterfall_all_uses_only_complete_periods():
    w = waterfall(parcels(), "Au", "g/t", ["reserve", "gc", "mill"])
    assert set(w.periods) == {"2026-01"}                    # 2026-02 has no mill stage
    one = waterfall(parcels(), "Au", "g/t", ["reserve", "gc", "mill"], for_period="2026-01")
    pd.testing.assert_series_equal(w.metal_change, one.metal_change)


def test_negative_tonnes_rejected():
    df = parcels()
    df.loc[0, "dry_t"] = -5
    with pytest.raises(ValueError):
        summarise_stages(df, {"Au": "g/t"})
