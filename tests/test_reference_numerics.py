"""Kriging and variograms checked against independent results.

The reference ordinary-kriging solver below is written from the textbook system (Journel and Huijbregts 1978,
Isaaks and Srivastava 1989) with its own spherical model, so a bug shared with ``minegeo.blockmodel.kriging``
cannot hide. Point kriging = a block with one discretisation point.
"""

import numpy as np
import pandas as pd
import pytest

from minegeo.blockmodel.kriging import Structure, Variogram, kriging, parse_variogram
from minegeo.blockmodel.variogram import experimental


def _sph(h, nugget, sill, a):
    h = np.asarray(h, float)
    g = np.where(h < a, nugget + sill * (1.5 * h / a - 0.5 * (h / a) ** 3), nugget + sill)
    return np.where(h > 1e-12, g, 0.0)


def _ok_reference(xyz, values, x0, nugget, sill, a):
    """Ordinary point kriging in the variogram form: [G 1; 1' 0] [w; mu] = [g0; 1]."""
    n = len(values)
    d = np.linalg.norm(xyz[:, None, :] - xyz[None, :, :], axis=-1)
    lhs = np.ones((n + 1, n + 1))
    lhs[:n, :n] = _sph(d, nugget, sill, a)
    lhs[n, n] = 0.0
    g0 = _sph(np.linalg.norm(xyz - x0, axis=1), nugget, sill, a)
    sol = np.linalg.solve(lhs, np.append(g0, 1.0))
    w, mu = sol[:n], sol[n]
    return float(w @ values), float(w @ g0 + mu), w


def _point_block(x, y, z):
    return pd.DataFrame({"x": [x], "y": [y], "z": [z], "dx": [1e-6], "dy": [1e-6], "dz": [1e-6]})


@pytest.mark.parametrize("nugget,sill,a", [(0.0, 1.0, 50.0), (0.3, 0.7, 40.0), (0.1, 2.0, 120.0)])
def test_ordinary_kriging_matches_reference_solver(nugget, sill, a):
    rng = np.random.default_rng(7)
    xyz = rng.uniform(0, 60, size=(9, 3))
    xyz[:, 2] /= 6
    vals = rng.lognormal(0, 0.8, size=9)
    x0 = np.array([31.0, 27.0, 5.0])
    samples = pd.DataFrame({"x": xyz[:, 0], "y": xyz[:, 1], "z": xyz[:, 2], "Au_gpt": vals})
    model = Variogram(nugget, [Structure("sph", sill, (a, a, a))])
    got = kriging(_point_block(*x0), samples, model, ["Au_gpt"], search_factor=10, max_samples=50,
                  min_samples=1, discretisation=(1, 1, 1))
    est, kv, _ = _ok_reference(xyz, vals, x0, nugget, sill, a)
    assert got["Au_gpt"].iloc[0] == pytest.approx(est, rel=1e-6)
    assert got["kv"].iloc[0] == pytest.approx(kv, rel=1e-6)
    assert int(got["n_samples"].iloc[0]) == 9


def test_kriging_is_exact_at_a_sample_without_nugget():
    xyz = np.array([[0.0, 0, 0], [20, 0, 0], [0, 25, 0], [15, 15, 0]])
    vals = np.array([1.0, 4.0, 2.5, 7.0])
    samples = pd.DataFrame({"x": xyz[:, 0], "y": xyz[:, 1], "z": xyz[:, 2], "Au_gpt": vals})
    model = parse_variogram("nugget=0; sph 1 60/60/60")
    got = kriging(_point_block(15, 15, 0), samples, model, ["Au_gpt"], min_samples=1, discretisation=(1, 1, 1))
    assert got["Au_gpt"].iloc[0] == pytest.approx(7.0, abs=1e-6)
    assert got["kv"].iloc[0] == pytest.approx(0.0, abs=1e-6)


def test_weights_sum_to_one_so_a_constant_field_is_reproduced():
    rng = np.random.default_rng(3)
    xyz = rng.uniform(0, 100, size=(30, 3))
    samples = pd.DataFrame({"x": xyz[:, 0], "y": xyz[:, 1], "z": xyz[:, 2], "Cu_pct": 1.25})
    blocks = pd.DataFrame({"x": [10.0, 50, 90], "y": [50.0, 50, 50], "z": [50.0, 50, 50],
                           "dx": 10.0, "dy": 10.0, "dz": 5.0})
    got = kriging(blocks, samples, parse_variogram("nugget=0.2; sph 0.8 80/50/30", azimuth=45), ["Cu_pct"],
                  search_factor=2)
    assert np.allclose(got["Cu_pct"], 1.25)


def test_symmetric_samples_get_equal_weight():
    samples = pd.DataFrame({"x": [-10.0, 10.0], "y": [0.0, 0.0], "z": [0.0, 0.0], "Zn_pct": [2.0, 6.0]})
    got = kriging(_point_block(0, 0, 0), samples, parse_variogram("nugget=0.1; sph 0.9 50/50/50"), ["Zn_pct"],
                  min_samples=1, discretisation=(1, 1, 1))
    assert got["Zn_pct"].iloc[0] == pytest.approx(4.0)


def test_pure_nugget_gives_the_mean_of_the_samples_found():
    samples = pd.DataFrame({"x": [1.0, 5, 9, 30], "y": 0.0, "z": 0.0, "Au_gpt": [1.0, 2, 6, 3]})
    model = Variogram(1.0, [Structure("sph", 1e-9, (40, 40, 40))])
    got = kriging(_point_block(5, 0, 0.5), samples, model, ["Au_gpt"], min_samples=1, discretisation=(1, 1, 1))
    assert got["Au_gpt"].iloc[0] == pytest.approx(3.0, rel=1e-4)


def test_anisotropy_prefers_samples_along_the_major_axis():
    # major axis north (azimuth 0): the north sample is "closer" in variogram distance than the east one
    samples = pd.DataFrame({"x": [0.0, 20.0], "y": [20.0, 0.0], "z": 0.0, "Au_gpt": [10.0, 0.0]})
    model = parse_variogram("nugget=0; sph 1 100/20/20", azimuth=0)
    got = kriging(_point_block(0, 0, 0), samples, model, ["Au_gpt"], min_samples=1, discretisation=(1, 1, 1),
                  search_factor=2)
    assert got["Au_gpt"].iloc[0] > 8.0


def test_spherical_model_values():
    m = parse_variogram("nugget=0.2; sph 0.8 50/50/50")
    h = np.array([[0, 0, 0], [25, 0, 0], [50, 0, 0], [80, 0, 0]], float)
    expected = [0.0, 0.2 + 0.8 * (1.5 * 0.5 - 0.5 * 0.125), 1.0, 1.0]
    assert np.allclose(m.gamma(h), expected)
    assert m.sill == pytest.approx(1.0)


def test_experimental_variogram_by_hand():
    # regular 1 m line along east: gamma(h) = mean of (z(x+h) - z(x))^2 / 2
    z = np.array([1.0, 3.0, 2.0, 5.0, 4.0, 6.0])
    s = pd.DataFrame({"x": np.arange(6.0), "y": 0.0, "z": 0.0, "Au_gpt": z})
    e = experimental(s, "Au_gpt", lag=1.0, n_lags=2)
    g1 = np.mean(np.diff(z) ** 2) / 2
    g2 = np.mean((z[2:] - z[:-2]) ** 2) / 2
    assert e["pairs"].tolist() == [5, 4]
    assert e["gamma"].tolist() == pytest.approx([g1, g2])
    assert e["distance"].tolist() == pytest.approx([1.0, 2.0])


def test_parse_variogram_rejects_nonsense():
    for bad in ["", "nugget=0.2", "sph 0.8", "sph x 40/20/10", "sph 0.8 40/-1/10", "cubic 1 40"]:
        with pytest.raises(ValueError):
            parse_variogram(bad).gamma(np.ones((1, 3)))
