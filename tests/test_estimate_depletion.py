import numpy as np
import pandas as pd
import pytest

from minegeo.blockmodel import idw, make_grid
from minegeo.survey import deplete_between_surfaces, deplete_drive


def test_make_grid_centres():
    g = make_grid((0, 0, 0), (5, 5, 5), (2, 3, 4))
    assert len(g) == 24 and g.x.min() == 2.5 and g.z.max() == 17.5


def test_idw_exact_at_sample_and_by_domain():
    blocks = pd.DataFrame({"x": [0.0, 10.0, 100.0], "y": 0.0, "z": 0.0, "domain": ["A", "A", "B"]})
    smp = pd.DataFrame({"x": [0.0, 20.0, 99.0, 0.5], "y": 0.0, "z": 0.0, "domain": ["A", "A", "B", "B"],
                        "Au_gpt": [1.0, 3.0, 9.0, 100.0]})
    out = idw(blocks, smp, power=2, radius=50, min_samples=1)
    assert out.Au_gpt.iloc[0] == pytest.approx((1 / 0.1**2 + 3 / 400) / (1 / 0.1**2 + 1 / 400), rel=1e-6)
    assert out.Au_gpt.iloc[1] == pytest.approx(2.0)                   # midway, equal weights
    assert out.Au_gpt.iloc[2] == pytest.approx(9.0)    # 100 g/t at x=0.5 is domain B but 99.5 m away: outside radius
    out2 = idw(blocks, smp, radius=5, min_samples=2)
    assert np.isnan(out2.Au_gpt.iloc[1]) and out2.n_samples.iloc[1] == 0   # nothing in range -> empty, not zero


def test_surface_depletion_one_bench():
    g = np.arange(0, 20.01, 2.5)
    xx, yy = np.meshgrid(g, g, indexing="ij")
    before = pd.DataFrame({"x": xx.ravel(), "y": yy.ravel(), "z": 100.0})
    after = before.assign(z=np.where((before.x <= 10), 95.0, 100.0))
    blocks = make_grid((0, 0, 85), (5, 5, 5), (4, 4, 3))
    m = deplete_between_surfaces(blocks, before, after)
    assert set(blocks[m].z) == {97.5} and set(blocks[m].x) == {2.5, 7.5} and m.sum() == 8


def test_drive_depletion_between_faces_and_around_a_corner():
    blocks = make_grid((0, 0, 0), (5, 5, 5), (10, 10, 2))
    cl = pd.DataFrame({"chainage": [0.0, 20.0, 40.0], "x": [2.5, 22.5, 22.5], "y": [2.5, 2.5, 22.5], "z": [0.0] * 3})
    w1 = deplete_drive(blocks, cl, 0, 20, 5, 5)
    assert sorted(blocks[w1].x) == [2.5, 7.5, 12.5, 17.5] and set(blocks[w1].z) == {2.5}
    w2 = deplete_drive(blocks, cl, 20, 40, 5, 5)
    assert not (w1 & w2).any() and set(blocks[w2].x) == {22.5} and w2.sum() == 4
