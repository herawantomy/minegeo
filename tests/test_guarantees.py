"""The guarantees in docs/API.md: inputs are not changed, results are deterministic, missing stays missing."""

import numpy as np
import pandas as pd

from minegeo.blockmodel import composite, idw, kriging, make_grid, parse_variogram
from minegeo.core.contract import validate
from minegeo.core.drillhole import add_xyz
from minegeo.production import check_table as prod_check
from minegeo.production import read_template, write_template
from minegeo.qaqc import run_qaqc
from minegeo.reconciliation import reconcile


def _data():
    rng = np.random.default_rng(5)
    collar = pd.DataFrame({"hole_id": ["H1", "H2"], "x": [0.0, 40.0], "y": [0.0, 0.0], "z": [100.0, 100.0],
                           "depth": [30.0, 30.0]})
    survey = pd.DataFrame({"hole_id": ["H1", "H2"], "depth": [0.0, 0.0], "azimuth": [90.0, 270.0],
                           "dip": [-60.0, -70.0]})
    iv = pd.DataFrame({"hole_id": ["H1"] * 15 + ["H2"] * 15, "from_m": np.tile(np.arange(0.0, 30, 2), 2),
                       "to_m": np.tile(np.arange(2.0, 32, 2), 2), "Au_gpt": rng.lognormal(0, 0.6, 30)})
    iv.loc[3, "Au_gpt"] = np.nan
    return collar, survey, iv


def _same(before: pd.DataFrame, after: pd.DataFrame):
    pd.testing.assert_frame_equal(before, after)


def test_inputs_are_not_changed(tmp_path):
    collar, survey, iv = _data()
    keep = [t.copy(deep=True) for t in (collar, survey, iv)]
    validate(iv, "interval", collar)
    xyz, _ = add_xyz(iv, collar, survey)
    comps, _ = composite(iv, 4.0)
    for a, b in zip(keep, (collar, survey, iv)):
        _same(a, b)
    samples = xyz.dropna(subset=["Au_gpt"])
    blocks = make_grid((0.0, -10.0, 75.0), (10.0, 10.0, 10.0), (5, 3, 3))
    s0, b0 = samples.copy(deep=True), blocks.copy(deep=True)
    kriging(blocks, samples, parse_variogram("nugget=0.2; sph 0.8 50/50/20"), ["Au_gpt"], min_samples=1)
    idw(blocks, samples, ["Au_gpt"], min_samples=1)
    _same(s0, samples)
    _same(b0, blocks)
    parcels = pd.DataFrame({"period": ["P"] * 2, "stage": ["a", "b"], "dry_t": [10.0, 12.0], "Au_gpt": [1.0, 0.9]})
    p0 = parcels.copy(deep=True)
    reconcile(parcels, {"Au_gpt": "g/t"}, {"F": ("a", "b")})
    _same(p0, parcels)
    assays = pd.DataFrame({"sample_id": ["S1"], "batch": ["B"], "sample_type": ["RC"], "standard_id": [""],
                           "parent_id": [""], "Au_gpt": [1.0]})
    a0 = assays.copy(deep=True)
    run_qaqc(assays)
    _same(a0, assays)
    mov = read_template(write_template("movements", tmp_path / "mv.xlsx"), sheet="Example").ready
    m0 = mov.copy(deep=True)
    prod_check(mov, "movements")
    _same(m0, mov)


def test_results_are_deterministic():
    collar, survey, iv = _data()
    xyz, _ = add_xyz(iv, collar, survey)
    samples = xyz.dropna(subset=["Au_gpt"])
    blocks = make_grid((0.0, -10.0, 75.0), (10.0, 10.0, 10.0), (5, 3, 3))
    model = parse_variogram("nugget=0.2; sph 0.8 50/50/20")
    a = kriging(blocks, samples, model, ["Au_gpt"], min_samples=1)
    b = kriging(blocks, samples, model, ["Au_gpt"], min_samples=1)
    _same(a, b)


def test_missing_stays_missing():
    _, _, iv = _data()
    one = iv[iv["hole_id"] == "H1"].iloc[:4].copy()
    one["Au_gpt"] = [1.0, np.nan, np.nan, np.nan]
    comps, _ = composite(one, 8.0, min_coverage=0.5)
    assert np.isnan(comps["Au_gpt"].iloc[0])                 # 2 of 8 m carry a grade: below min_coverage
    far = pd.DataFrame({"x": [0.0], "y": [0.0], "z": [0.0], "Au_gpt": [1.0]})
    blocks = make_grid((1000.0, 1000.0, 0.0), (10.0, 10.0, 10.0), (1, 1, 1))
    est = idw(blocks, far, ["Au_gpt"], radius=50)
    assert np.isnan(est["Au_gpt"].iloc[0]) and est["n_samples"].iloc[0] == 0
