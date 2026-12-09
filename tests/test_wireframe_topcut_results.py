"""Surpac wireframes, kriging inside wireframes, top-cut, density through compositing, and run results saved to a
results DuckDB."""

import base64
import struct

import numpy as np
import pandas as pd
import pytest
import yaml

from minegeo.app import App
from minegeo.blockmodel import composite
from minegeo.core.wireframe import inside_any, load_wireframes, read_surpac

CUBE_V = [(100, 200, 50), (110, 200, 50), (110, 210, 50), (100, 210, 50),
          (100, 200, 60), (110, 200, 60), (110, 210, 60), (100, 210, 60)]
CUBE_T = [(1, 3, 2), (1, 4, 3), (5, 6, 7), (5, 7, 8), (1, 2, 6), (1, 6, 5),
          (2, 3, 7), (2, 7, 6), (3, 4, 8), (3, 8, 7), (4, 1, 5), (4, 5, 8)]


def write_surpac_cube(folder, name="cube"):
    """A 10 m cube as a Surpac binary .str / .dtm pair, with a (0, 0, 0) string separator as real files have."""
    rec = b"".join(struct.pack(">iBddd", 1, 1, y, x, z) for x, y, z in CUBE_V)
    rec += struct.pack(">iBddd", 0, 0, 0.0, 0.0, 0.0)
    (folder / f"{name}.str").write_bytes(b"cube,1;\r\n0, 0, 0, 0\r\n" + b"\x00" * 4 + rec + b"END")
    tris = b"".join(b"\x03" + struct.pack(">i", i + 1) + struct.pack(">3i", *t) + struct.pack(">3i", 0, 0, 0)
                    + struct.pack(">i", 0) for i, t in enumerate(CUBE_T))
    head = b"cube.str,1;algorithm=standard;fields=x,y\r\nEND\x00"
    (folder / f"{name}.dtm").write_bytes(head + b"\x02" + struct.pack(">i", 1) + b"neighbours=no;validated=true"
                                         + b"\x00\x00" + tris + b"\xff")
    return folder / f"{name}.str"


def test_read_surpac_cube(tmp_path):
    m = read_surpac(write_surpac_cube(tmp_path))
    lo, hi = m.bounds
    assert list(lo) == [100, 200, 50] and list(hi) == [110, 210, 60]        # the (0,0,0) separator is not a vertex
    assert abs(m.signed_volume()) == pytest.approx(1000.0)
    inside = inside_any([m], np.array([[105, 205, 55], [95, 205, 55], [105, 205, 65]]))
    assert inside.tolist() == [True, False, False]


def test_load_wireframes_patterns_and_errors(tmp_path):
    write_surpac_cube(tmp_path, "unit_1")
    write_surpac_cube(tmp_path, "unit_2")
    assert len(load_wireframes(str(tmp_path / "unit_*.str"))) == 2
    assert len(load_wireframes(f"{tmp_path / 'unit_1.str'}; {tmp_path / 'unit_1.dtm'}")) == 1   # a pair counts once
    with pytest.raises(ValueError, match="no wireframe"):
        load_wireframes(str(tmp_path / "nothing_*.str"))
    (tmp_path / "x.obj").write_text("v 0 0 0")
    with pytest.raises(ValueError, match="Surpac"):
        load_wireframes(str(tmp_path / "x.obj"))
    (tmp_path / "lonely.str").write_bytes(b"x")
    with pytest.raises(ValueError, match="both .str and .dtm"):
        load_wireframes(str(tmp_path / "lonely.str"))


def test_composite_carries_density():
    iv = pd.DataFrame({"hole_id": "H1", "from_m": [0.0, 1.0, 2.0, 3.0], "to_m": [1.0, 2.0, 3.0, 4.0],
                       "Au_ppm": [1.0, 2.0, 3.0, 4.0], "density": [2.6, np.nan, 2.8, 3.0]})
    c, _ = composite(iv, 2.0)
    assert c["density"].tolist() == pytest.approx([2.6, 2.9])           # mean of the measured part


def _b64(path):
    return {"filename": path.name, "b64": base64.b64encode(path.read_bytes()).decode()}


def test_kriging_inside_wireframes_with_top_cut_and_density(tmp_path):
    rng = np.random.default_rng(4)
    xyz = rng.uniform([90, 190, 40], [120, 220, 70], size=(200, 3))
    comps = pd.DataFrame({"x": xyz[:, 0], "y": xyz[:, 1], "z": xyz[:, 2], "Au_ppm": rng.lognormal(0, 1, 200),
                          "Cu_pct": rng.uniform(0, 1, 200), "density": rng.normal(2.8, 0.1, 200)})
    comps.loc[0, "Au_ppm"] = 500.0
    comps.to_csv(tmp_path / "comps.csv", index=False)
    wf = write_surpac_cube(tmp_path)
    res = App(tmp_path / "runs").run("kriging", {"variogram": "nugget=0.2; sph 0.8 30/30/30", "block_size": "5, 5, 5",
                                                 "min_samples": "2", "grades": "Au", "top_cut": "Au_gpt=20",
                                                 "wireframes": str(wf), "wireframe_domain": "VEIN"},
                                     {"composites": _b64(tmp_path / "comps.csv")})
    assert res["ok"], res["summary"]
    s = " ".join(res["summary"])
    assert "Au_gpt read as Au_ppm" in s and "top-cut Au_ppm at 20" in s and "domain VEIN" in s
    bm = pd.read_csv(tmp_path / "runs" / res["run"] / "block_model_ok.csv")
    assert len(bm) and set(bm["domain"]) == {"VEIN"}
    assert bm["x"].between(100, 110).all() and bm["y"].between(200, 210).all() and bm["z"].between(50, 60).all()
    assert bm["Au_ppm"].max() <= 20 and "Cu_pct" not in bm.columns and bm["density"].between(2.5, 3.1).all()


def test_run_results_are_saved_to_the_results_database(tmp_path):
    duckdb = pytest.importorskip("duckdb")
    db = tmp_path / "mine.duckdb"
    con = duckdb.connect(str(db))
    con.execute("CREATE TABLE collar AS SELECT 'H1' hole_id, 0.0 x, 0.0 y, 100.0 z, 20.0 depth, 'LOCAL' crs")
    con.execute("CREATE TABLE survey AS SELECT 'H1' hole_id, 0.0 depth, 0.0 azimuth, -90.0 dip")
    con.close()
    spec = {"name": "t", "database": {"kind": "duckdb", "path": db.name}, "results": "same",
            "params": {"dataset": "P1"}, "tables": {"collar": {"from": "collar"}, "survey": {"from": "survey"}}}
    (tmp_path / "src.yaml").write_text(yaml.safe_dump(spec), encoding="utf-8")
    app = App(tmp_path / "runs")
    assert app.connect_source(str(tmp_path / "src.yaml"))["ok"]
    for _ in range(2):
        res = app.run("desurvey", {}, {}, use_source=True)
        assert res["ok"] and "results also saved to mine.duckdb" in res["summary"][-1]
    con = duckdb.connect(str(db), read_only=True)
    runs = con.execute("SELECT recipe, dataset FROM results.runs").fetchall()
    traces = con.execute("SELECT count(DISTINCT run), count(*) FROM results.desurvey__hole_traces").fetchone()
    con.close()
    assert runs == [("desurvey", "P1"), ("desurvey", "P1")] and traces == (2, 4)
    spec["results"] = "out.sqlite"
    (tmp_path / "bad.yaml").write_text(yaml.safe_dump(spec), encoding="utf-8")
    assert not app.connect_source(str(tmp_path / "bad.yaml"))["ok"]     # results only ever go to a .duckdb
