import numpy as np
import pandas as pd
import pytest

from minegeo.gradecontrol import (
    DEFAULT_MINERALISED,
    DEFAULT_ORE,
    class_summary,
    classify,
    equivalent_factors,
    metal_equivalent,
    net_value_per_unit,
)

BLOCKS = pd.DataFrame({"dx": 5.0, "dy": 5.0, "dz": 5.0, "density": 2.8,
                       "Au_gpt": [1.2, 0.2, 0.05, np.nan, 0.05],
                       "Cu_pct": [0.1, 0.05, 1.5, np.nan, 0.05],
                       "Zn_pct": [0.2, 0.1, 0.1, np.nan, 0.4]})


def test_net_value_and_equivalent_factors():
    assert net_value_per_unit("Cu_pct", 12100) == pytest.approx(121.0)            # 1 % Cu = 10 kg x $12.1
    assert net_value_per_unit("Au_gpt", 3110.34768) == pytest.approx(100.0)       # 1 g/t at $100/g
    f = equivalent_factors("Cu_pct", {"Cu_pct": 12100, "Au_gpt": 3760, "Zn_pct": 3540},
                           {"Cu_pct": 0.88, "Au_gpt": 0.65, "Zn_pct": 0.85},
                           {"Cu_pct": 0.965, "Au_gpt": 0.9, "Zn_pct": 0.85})
    assert f["Cu_pct"] == 1 and f["Au_gpt"] == pytest.approx(0.688, abs=0.001)
    assert f["Zn_pct"] == pytest.approx(0.249, abs=0.001)
    with pytest.raises(ValueError):
        net_value_per_unit("gold", 1)


def test_classify_any_with_defaults():
    cls = classify(BLOCKS, [("Ore", DEFAULT_ORE), ("Mineralised", DEFAULT_MINERALISED)])
    assert cls.tolist() == ["Ore", "Mineralised", "Ore", "Unestimated", "Mineralised"]


def test_classify_equivalent_and_missing_grade_not_zero():
    eq = metal_equivalent(BLOCKS, {"Cu_pct": 1.0, "Au_gpt": 0.7})
    assert eq.iloc[0] == pytest.approx(0.1 + 0.84) and np.isnan(eq.iloc[3])
    cls = classify(BLOCKS.assign(CuEq_pct=eq), [("Ore", 0.8), ("Mineralised", 0.1)], mode="equivalent",
                   column="CuEq_pct")
    assert cls.tolist() == ["Ore", "Mineralised", "Ore", "Unestimated", "Waste"]


def test_class_summary_tonnes_and_metal():
    b = BLOCKS.assign(cls=["Ore", "W", "Ore", "W", "W"])
    s = class_summary(b, "cls").set_index("class")
    assert s.loc["Ore", "tonnes"] == pytest.approx(2 * 125 * 2.8)
    assert s.loc["Ore", "Cu_pct"] == pytest.approx(0.8) and s.loc["Ore", "Au_metal_g"] == pytest.approx(350 * 1.25)
