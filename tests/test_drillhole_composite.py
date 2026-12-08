import numpy as np
import pandas as pd
import pytest

from minegeo.blockmodel import composite, length_check
from minegeo.cli import main
from minegeo.core.contract import contract_markdown, validate
from minegeo.core.drillhole import add_xyz, locate, stations

COLLAR = pd.DataFrame({"hole_id": ["V1", "I1", "C1", "N1"], "x": [1000.0, 2000.0, 3000.0, 4000.0],
                       "y": [5000.0] * 4, "z": [500.0] * 4, "depth": [100.0, 100.0, 120.0, 50.0],
                       "crs": ["EPSG:32633"] * 4, "azimuth": [np.nan, np.nan, np.nan, 90.0],
                       "dip": [np.nan, np.nan, np.nan, -60.0]})
SURVEY = pd.DataFrame({"hole_id": ["V1", "I1", "I1", "C1", "C1", "C1"],
                       "depth": [0.0, 0.0, 100.0, 0.0, 60.0, 120.0],
                       "azimuth": [0.0, 90.0, 90.0, 0.0, 0.0, 0.0],
                       "dip": [-90.0, -60.0, -60.0, -90.0, -60.0, -30.0]})


def test_vertical_and_straight_inclined():
    st, _ = stations(COLLAR, SURVEY)
    p = locate(st, ["V1", "I1"], [50.0, 100.0])
    assert p[0] == pytest.approx([1000, 5000, 450])
    assert p[1] == pytest.approx([2000 + 100 * np.cos(np.radians(60)), 5000, 500 - 100 * np.sin(np.radians(60))])


def test_curved_hole_matches_circular_arc():
    # vertical to dip -60 over 60 m is a quarter... a 30 deg arc: radius = 60 / (pi/6)
    st, _ = stations(COLLAR, SURVEY)
    r = 60.0 / (np.pi / 6)
    p = locate(st, ["C1"], [60.0])[0]
    assert p[1] - 5000 == pytest.approx(r * (1 - np.cos(np.pi / 6)), abs=1e-6)     # northing gained
    assert 500 - p[2] == pytest.approx(r * np.sin(np.pi / 6), abs=1e-6)            # depth below collar
    half = locate(st, ["C1"], [30.0])[0]                                            # point inside the arc
    assert half[1] - 5000 == pytest.approx(r * (1 - np.cos(np.pi / 12)), abs=1e-6)


def test_hole_without_survey_uses_collar_orientation_and_is_reported():
    st, issues = stations(COLLAR, SURVEY)
    p = locate(st, ["N1"], [50.0])[0]
    assert p[0] - 4000 == pytest.approx(25.0) and 500 - p[2] == pytest.approx(50 * np.sin(np.radians(60)))
    assert "collar_orientation" in set(issues.check)
    st2, issues2 = stations(COLLAR.drop(columns=["azimuth", "dip"]), SURVEY[SURVEY.hole_id != "V1"])
    assert "no_survey" in set(issues2.check)


def test_add_xyz_midpoints():
    iv = pd.DataFrame({"hole_id": ["V1", "V1"], "from_m": [0.0, 10.0], "to_m": [10.0, 20.0]})
    out, _ = add_xyz(iv, COLLAR, SURVEY, ends=True)
    assert out.z.tolist() == pytest.approx([495, 485]) and out.z_to.iloc[1] == pytest.approx(480)


def _iv():
    return pd.DataFrame({"hole_id": ["H1"] * 5, "from_m": [0, 1, 2, 3.5, 5], "to_m": [1, 2, 3.5, 5, 6.2],
                         "Au_gpt": [1.0, 3.0, 2.0, np.nan, 4.0], "domain": ["A", "A", "A", "B", "B"]})


def test_composite_equal_breaks_at_domain():
    comps, issues = composite(_iv(), 2.0)
    a = comps[comps.domain == "A"]
    assert a.from_m.tolist() == pytest.approx([0.0, 1.75]) and a.to_m.iloc[-1] == pytest.approx(3.5)
    assert a.Au_gpt.iloc[0] == pytest.approx((1 * 1 + 0.75 * 3) / 1.75)
    b = comps[comps.domain == "B"].iloc[0]
    assert b.length == pytest.approx(2.7) and b.coverage == pytest.approx(1.0)
    assert np.isnan(b.Au_gpt) and "low_coverage" in set(issues.check)     # only 1.2 of 2.7 m has a grade


def test_composite_lower_coverage_rule_keeps_grade():
    comps, issues = composite(_iv(), 2.0, min_coverage=0.4)
    b = comps[comps.domain == "B"].iloc[0]
    assert b.Au_gpt == pytest.approx(4.0) and issues.empty                # missing grade is not counted as zero


def test_composite_keep_drop_and_metal_conservation():
    iv = pd.DataFrame({"hole_id": ["H1"] * 3, "from_m": [0, 2, 4], "to_m": [2, 4, 5.4], "Au_gpt": [1.0, 2.0, 3.0]})
    keep, _ = composite(iv, 2.0, residual="keep")
    assert keep.length.tolist() == pytest.approx([2, 2, 1.4])
    chk = length_check(iv, keep, "Au_gpt")
    assert chk["length_in"] == pytest.approx(chk["length_out"]) and chk["metal_in"] == pytest.approx(chk["metal_out"])
    drop, _ = composite(iv, 2.0, residual="drop", min_coverage=0.8)
    assert drop.length.tolist() == pytest.approx([2, 2])
    with pytest.raises(ValueError):
        composite(iv, 0)


def test_contract_validation():
    bad = pd.DataFrame({"hole_id": ["V1", "V1", "X9"], "from_m": [0, 5, 0], "to_m": [6, 4, 1], "Cu_pct": [1, 120, 0]})
    iss = validate(bad, "interval", collar=COLLAR)
    assert {"from_not_below_to", "out_of_range", "unknown_hole", "overlap"} <= set(iss.check)
    assert "missing_column" in set(validate(COLLAR.drop(columns="crs"), "collar").check)
    assert "## collar" in contract_markdown()


def test_cli_validate_desurvey_composite(tmp_path):
    COLLAR.to_csv(tmp_path / "collar.csv", index=False)
    SURVEY.to_csv(tmp_path / "survey.csv", index=False)
    _iv().assign(hole_id="V1").to_csv(tmp_path / "iv.csv", index=False)
    assert main(["validate", str(tmp_path / "collar.csv"), "--table", "collar", "--out", str(tmp_path / "v")]) == 0
    assert main(["composite", str(tmp_path / "iv.csv"), "--length", "2", "--collar", str(tmp_path / "collar.csv"),
                 "--survey", str(tmp_path / "survey.csv"), "--out", str(tmp_path / "c")]) == 0
    out = pd.read_csv(tmp_path / "c" / "composites.csv")
    assert {"x", "y", "z", "Au_gpt"} <= set(out.columns) and out.z.notna().all()
