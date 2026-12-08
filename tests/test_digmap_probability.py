import numpy as np
import pandas as pd
import pytest

from minegeo.blockmodel import make_grid
from minegeo.digmap import approve, inside, parse_wkt, polygon_tonnes, propose_polygons
from minegeo.gradecontrol import classify_probability, indicator_variogram, ore_probability, slider_data


def _bench(pattern, dx=5.0):
    """Blocks on one bench from a text picture: '#' = ore, '.' = waste (top row = north)."""
    rows = pattern.strip().splitlines()
    g = make_grid((0.0, 0.0, 0.0), (dx, dx, 5.0), (len(rows[0]), len(rows), 1))
    ore = np.array([rows[len(rows) - 1 - j][i] == "#" for i, j in zip(g.ix, g.iy)])
    g["density"] = 2.0
    g["Au_gpt"] = np.where(ore, 2.0, 0.2)
    return g, ore


def test_polygon_outline_area_hole_and_min_width():
    blocks, ore = _bench("""
.......
.#####.
.#...#.
.#####.
...#...
.......""")
    polys, owner = propose_polygons(blocks, ore, min_width=5.0, crs="EPSG:32633")
    assert len(polys) == 1
    p = polys.iloc[0]
    assert p.status == "draft" and p.blocks == 13 and p.area_m2 == pytest.approx(13 * 25)
    rings = parse_wkt(p.wkt)
    assert len(rings) == 2                                            # outer ring + the hole
    assert inside([17.5], [17.5], rings).tolist() == [False]          # centre of the hole is outside
    assert inside([7.5], [17.5], rings).tolist() == [True]
    assert p.tonnes == pytest.approx(13 * 125 * 2.0) and p.Au_gpt == pytest.approx(2.0)
    wide, _ = propose_polygons(blocks, ore, min_width=10.0, crs="EPSG:32633")
    assert wide.empty or wide.blocks.sum() < 13                       # 1-block-wide parts removed


def test_polygon_tonnes_by_class_and_approval():
    blocks, ore = _bench("""
####
####
....""")
    blocks["class"] = np.where(ore, "Ore", "Waste")
    blast = pd.DataFrame({"polygon_id": ["B1"], "bench": ["2.5"],
                          "wkt": ["POLYGON ((0 0, 20 0, 20 10, 0 10, 0 0))"]})
    t = polygon_tonnes(blast, blocks).set_index("class")
    assert t.loc["Ore", "blocks"] == 4 and t.loc["Waste", "blocks"] == 4
    assert t.loc["Ore", "Au_gpt"] == pytest.approx(2.0)
    polys, _ = propose_polygons(blocks, ore, min_width=5.0, crs="EPSG:32633")
    ok = approve(polys, "all", "A. Geologist", "checked on site", date="2026-12-08")
    assert set(ok.status) == {"approved"} and ok.approved_date.iloc[0] == "2026-12-08"
    with pytest.raises(ValueError):
        approve(polys, ["NOPE"], "A. Geologist")
    with pytest.raises(ValueError):
        approve(polys, "all", " ")


def test_ore_probability_and_classes():
    x = np.arange(0, 100, 5.0)
    smp = pd.DataFrame({"x": x, "y": 0.0, "z": 2.5, "Au_gpt": np.where(x < 50, 3.0, 0.2)})
    blocks = make_grid((0.0, -2.5, 0.0), (5.0, 5.0, 5.0), (20, 1, 1)).assign(density=2.7)
    model = indicator_variogram((30.0, 30.0, 30.0), nugget_fraction=0.1)
    prob = ore_probability(blocks, smp, "Au_gpt", [1.0, 2.5], model, min_samples=2)
    p = prob["P_1"].to_numpy()
    assert p[0] > 0.9 and p[-1] < 0.2 and np.all((p >= 0) & (p <= 1))   # edge blocks pulled a little to 50 %
    assert p[8] > p[11]                                                   # falls across the ore boundary at 50 m
    cls = classify_probability(prob["P_1"], 0.7)
    assert cls.iloc[0] == "Ore" and cls.iloc[-1] == "Waste"
    with pytest.raises(ValueError):
        classify_probability(prob["P_1"], 0.3)
    data = slider_data(prob, "Au_gpt", [1.0, 2.5])
    assert data["cutoffs"] == [1.0, 2.5] and len(data["benches"][0]["blocks"]) == 20
    assert len(data["benches"][0]["blocks"][0]) == 6                 # x, y, tonnes, grade, P per cut-off
