import numpy as np
import pandas as pd
import pytest

from minegeo.blockmodel import (
    Structure,
    Variogram,
    directional_model,
    experimental,
    fit_spherical,
    kriging,
    parse_variogram,
    variogram_text,
)

ISO = Variogram(0.0, [Structure("sph", 1.0, (100.0, 100.0, 100.0))])


def _blocks(xyz, size=1.0):
    return pd.DataFrame({"x": [p[0] for p in xyz], "y": [p[1] for p in xyz], "z": [p[2] for p in xyz],
                         "dx": size, "dy": size, "dz": size})


def test_variogram_shapes_and_rotation():
    assert ISO.gamma(np.array([0.0, 0.0, 0.0])) == 0
    assert ISO.gamma(np.array([100.0, 0.0, 0.0])) == pytest.approx(1.0)
    assert ISO.gamma(np.array([50.0, 0.0, 0.0])) == pytest.approx(1.5 * 0.5 - 0.5 * 0.125)
    an = Variogram(0.1, [Structure("sph", 0.9, (100.0, 50.0, 10.0))], azimuth=90.0)
    assert an.gamma(np.array([50.0, 0.0, 0.0])) < an.gamma(np.array([0.0, 50.0, 0.0]))   # major axis points east
    r = an.rotation()
    assert r @ r.T == pytest.approx(np.eye(3))


def test_parse_and_text_round_trip():
    v = parse_variogram("nugget=0.2; sph 0.5 40/25/10; exp 0.3 120", azimuth=30, dip=10)
    assert v.sill == pytest.approx(1.0) and v.structures[1].ranges == (120.0, 120.0, 120.0)
    assert parse_variogram(variogram_text(v)).sill == pytest.approx(1.0)
    with pytest.raises(ValueError):
        parse_variogram("sph 0.5")


def test_kriging_symmetry_exactness_and_variance():
    smp = pd.DataFrame({"x": [-10.0, 10.0, 0.0, 0.0], "y": [0.0, 0.0, -10.0, 10.0], "z": 0.0,
                        "Au_gpt": [1.0, 3.0, 2.0, 2.0]})
    out = kriging(_blocks([(0, 0, 0), (-10, 0, 0), (60, 0, 0)], 0.01), smp, ISO, min_samples=2,
                  discretisation=(1, 1, 1))
    assert out.Au_gpt.iloc[0] == pytest.approx(2.0)                  # symmetric: equal weights
    assert out.Au_gpt.iloc[1] == pytest.approx(1.0, abs=1e-6)        # no nugget: exact at a sample
    assert out.kv.iloc[1] == pytest.approx(0.0, abs=1e-6)
    assert out.kv.iloc[2] > out.kv.iloc[0] > 0                        # further away = more uncertain
    far = kriging(_blocks([(1000, 0, 0)]), smp, ISO, min_samples=2)
    assert np.isnan(far.Au_gpt.iloc[0]) and far.n_samples.iloc[0] == 0   # outside the search: empty, not zero


def test_variogram_fit_recovers_range():
    rng = np.random.default_rng(1)
    x = np.arange(0, 600, 5.0)
    # 1-D moving-average field: correlated over ~60 m
    noise = rng.normal(size=len(x) + 12)
    z = np.convolve(noise, np.ones(12) / 12, mode="valid")[: len(x)]
    smp = pd.DataFrame({"x": x, "y": 0.0, "z": 0.0, "Au_gpt": z})
    e = experimental(smp, "Au_gpt", 5.0, 30, azimuth=90, dip=0)
    assert e.pairs.iloc[0] > 0 and e.gamma.iloc[-1] > e.gamma.iloc[0]
    fit = fit_spherical(e)
    assert 30 < fit["range"] < 110 and fit["nugget"] < fit["sill"]
    model, table = directional_model(smp.assign(y=rng.normal(0, 0.01, len(x))), "Au_gpt", 5.0, 30, azimuth=90)
    assert model.structures[0].ranges[0] == pytest.approx(fit["range"], rel=0.2)
    assert set(table.direction.str.split().str[0]) == {"major", "semi", "minor"}


def test_report_pack_sections_and_charts(tmp_path):
    from openpyxl import load_workbook

    from minegeo.reporting import kind_of, report_pack

    recon = pd.DataFrame({"period": ["W1", "W1"], "factor": ["F1", "F2"], "tonnage_factor": [1.02, 0.97],
                          "grade_factor": [0.95, 1.01], "metal_factor": [0.97, 0.98], "status": ["ok", "ok"]})
    classes = pd.DataFrame({"class": ["Ore", "Waste"], "tonnes": [1000.0, 5000.0], "Au_gpt": [2.1, 0.1]})
    other = pd.DataFrame({"a": [1, 2]})
    assert [kind_of(t) for t in (recon, classes, other)] == ["recon", "classes", "table"]
    p = report_pack(tmp_path / "r.xlsx", {"Recon": recon, "Classes": classes, "Other": other}, period="Jan 2026",
                    prepared_by="A. Geologist")
    wb = load_workbook(p)
    assert wb.sheetnames == ["Summary", "Recon", "Classes", "Other"]
    assert len(wb["Recon"]._charts) == 1 and len(wb["Classes"]._charts) == 1 and not wb["Other"]._charts
    summary = [c.value for row in wb["Summary"].iter_rows() for c in row if c.value]
    assert "Jan 2026" in summary and "A. Geologist" in summary
    assert any("F1 metal 0.97-0.97" in str(v) for v in summary)
