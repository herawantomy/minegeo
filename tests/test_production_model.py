import numpy as np
import pandas as pd
import pytest

from minegeo.blockmodel import make_grid
from minegeo.production import mined_summary, save_version, start_model, update
from minegeo.reconciliation import reconcile
from minegeo.survey import deplete_fraction, read_surface, to_grid


def _flat(z, n=11, step=10.0):
    g = np.arange(n) * step
    gx, gy = np.meshgrid(g, g, indexing="ij")
    return pd.DataFrame({"x": gx.ravel(), "y": gy.ravel(), "z": float(z)})


def test_partial_fraction_between_flat_surfaces():
    blocks = make_grid((20.0, 20.0, 90.0), (10.0, 10.0, 10.0), (2, 2, 2))      # benches 90-100 and 100-110
    f = deplete_fraction(blocks, _flat(107.5), _flat(95.0))
    upper = blocks.z > 100
    assert f[upper.to_numpy()] == pytest.approx(0.75) and f[~upper.to_numpy()] == pytest.approx(0.5)


def test_read_esri_ascii_dxf_and_scattered(tmp_path):
    (tmp_path / "s.asc").write_text("ncols 3\nnrows 2\nxllcorner 0\nyllcorner 0\ncellsize 10\nNODATA_value -9999\n"
                                    "1 2 3\n4 5 -9999\n", encoding="utf-8")
    g = read_surface(tmp_path / "s.asc")
    top_left = g[(g.x == 5) & (g.y == 15)].z.iloc[0]
    assert top_left == 1 and g[(g.x == 25) & (g.y == 5)].z.isna().all()       # first row is the north row
    dxf = ["0", "SECTION", "2", "ENTITIES",
           "0", "3DFACE", "8", "0", "10", "0", "20", "0", "30", "100", "11", "50", "21", "0", "31", "100",
           "12", "50", "22", "50", "32", "110", "13", "0", "23", "50", "33", "110",
           "0", "ENDSEC", "0", "EOF"]
    (tmp_path / "s.dxf").write_text("\n".join(dxf) + "\n", encoding="utf-8")
    s = read_surface(tmp_path / "s.dxf", cell=10.0)
    assert s.z.min() == pytest.approx(100) and s.z.max() == pytest.approx(110)
    pts = pd.DataFrame({"x": [0, 100, 0, 100, 50], "y": [0, 0, 100, 100, 50], "z": [1.0, 1.0, 1.0, 1.0, 1.0]})
    assert to_grid(pts, cell=25.0).z.dropna().eq(1.0).all()
    with pytest.raises(ValueError):
        read_surface(tmp_path / "s.shp")


def test_production_model_periods_cap_and_recon(tmp_path):
    blocks = make_grid((20.0, 20.0, 90.0), (10.0, 10.0, 10.0), (2, 2, 2)).assign(density=2.5, Au_gpt=2.0,
                                                                                    **{"class": "Ore"})
    m = start_model(blocks)
    m, inc1 = update(m, deplete_fraction(m, _flat(110.0), _flat(100.0)), "W1")
    m, inc2 = update(m, np.ones(len(m)), "W2")                             # cannot mine the top bench twice
    assert inc1.sum() == pytest.approx(4) and inc2.sum() == pytest.approx(4)
    assert m.mined_fraction.max() == pytest.approx(1.0)
    with pytest.raises(ValueError):
        update(m, np.zeros(len(m)), "W1")
    summ, parcels = mined_summary(m, "W1")
    assert summ.tonnes.iloc[0] == pytest.approx(4 * 1000 * 2.5) and summ.Au_gpt.iloc[0] == pytest.approx(2.0)
    gc = pd.DataFrame({"period": ["W1"], "stage": ["gc_model"], "dry_t": [10000.0], "Au_gpt": [2.2]})
    res = reconcile(pd.concat([gc, parcels]), {"Au_gpt": "g/t"}, {"MCF": ("mined", "gc_model")})
    assert res[res.period == "W1"].grade_factor.iloc[0] == pytest.approx(2.0 / 2.2)
    p = save_version(m, tmp_path, "W1", summ)
    save_version(m, tmp_path, "W2")
    assert p.name == "production_model_W1.csv"
    assert len(pd.read_csv(tmp_path / "production_history.csv")) == 2
