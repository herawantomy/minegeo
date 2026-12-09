import base64
import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pandas as pd
import pytest

from minegeo.app import RECIPES, App, server
from minegeo.app.server import make_handler
from minegeo.core.contract import validate
from minegeo.toolkit import demo_deposit


def test_demo_deposit_follows_contract():
    d = demo_deposit()
    assert validate(d["collar"], "collar").empty
    assert not (validate(d["assay"], "interval", d["collar"]).level == "error").any()
    assert d["assay"].domain.eq("VEIN").any() and d["assay"].Au_gpt.isna().any()


DEMO_MINE = Path(__file__).resolve().parents[1] / "examples" / "demo_mine"


@pytest.mark.parametrize("rid", [r.id for r in RECIPES if not r.planned and any(f.demo for f in r.files)])
def test_every_demo_recipe_runs(tmp_path, rid, monkeypatch):
    monkeypatch.setattr(server, "DEMO_MINE", DEMO_MINE)      # as the installer does with MINEGEO_DEMO
    res = App(tmp_path).run(rid, {}, {}, use_demo=True)
    assert res["ok"], res["summary"]
    assert (tmp_path / res["run"] / "run.json").exists() and (tmp_path / res["run"] / "issues.csv").exists()
    assert not list(tmp_path.glob("*.partial"))


def test_upload_repeat_and_plain_errors(tmp_path):
    app = App(tmp_path)
    csv = demo_deposit()["assay"].head(200).to_csv(index=False).encode()
    files = {"intervals": {"filename": "my assays.csv", "b64": base64.b64encode(csv).decode()}}
    first = app.run("composite", {"length": "3", "residual": "keep"}, files)
    assert first["ok"] and "composites.csv" in first["files"]
    again = app.run("composite", {}, {}, from_run=first["run"])         # repeat last run: same file, same settings
    assert again["ok"] and again["params"]["length"] == 3.0 and again["params"]["residual"] == "keep"
    a = pd.read_csv(tmp_path / first["run"] / "composites.csv")
    b = pd.read_csv(tmp_path / again["run"] / "composites.csv")
    pd.testing.assert_frame_equal(a, b)
    missing = app.run("composite", {}, {})
    assert not missing["ok"] and "choose a file" in missing["error"]
    bad = app.run("composite", {"length": "abc"}, files)
    assert not bad["ok"] and "must be a number" in bad["error"]
    planned = app.run("ore_map", {}, {})
    assert not planned["ok"]


def test_failed_run_is_kept_and_named(tmp_path):
    files = {"stages": {"filename": "s.csv", "b64": base64.b64encode(b"period,stage\n1,a\n").decode()}}
    res = App(tmp_path).run("recon", {}, files)
    assert res["status"] == "failed" and res["run"].endswith("_failed")
    assert "could not run" in res["summary"][0]


def test_http_endpoints(tmp_path):
    app = App(tmp_path)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        page = urllib.request.urlopen(base + "/").read().decode()
        assert "MineGeo" in page and "cdn" not in page.lower()          # works offline: no external resources
        recipes = json.loads(urllib.request.urlopen(base + "/api/recipes").read())
        assert set(recipes["stages"]) == {"A", "B", "C", "D", "E"}
        req = urllib.request.Request(base + "/api/run", data=json.dumps({"recipe": "desurvey", "use_demo": True})
                                     .encode(), headers={"Content-Type": "application/json"})
        res = json.loads(urllib.request.urlopen(req).read())
        assert res["ok"]
        f = urllib.request.urlopen(f"{base}/files/{res['run']}/hole_traces.csv").read().decode()
        assert f.startswith("hole_id")
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(f"{base}/files/{res['run']}/..%2F..%2Fsecret.txt")
    finally:
        httpd.shutdown()


def test_missing_demo_mine_gives_a_clear_message(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "DEMO_MINE", tmp_path / "no_demo_here")
    res = App(tmp_path).run("kriging", {}, {}, use_demo=True)
    assert not res["ok"] and "MINEGEO_DEMO" in res["error"]


def test_ppm_and_gpt_are_the_same_grade(tmp_path):
    from minegeo.app.recipes import _grade_in

    assert _grade_in(["x", "Au_ppm"], "Au_gpt") == "Au_ppm" and _grade_in(["Au_gpt"], "Au_ppm") == "Au_gpt"
    assert _grade_in(["Au_ppb"], "Au_gpt") is None and _grade_in(["Cu_pct"], "Cu_pct") == "Cu_pct"
    blocks = pd.DataFrame({"x": [0.0, 10.0], "y": 0.0, "z": 0.0, "dx": 10.0, "dy": 10.0, "dz": 5.0,
                           "Au_ppm": [2.0, 0.05], "Ag_ppm": [10.0, 1.0]})
    blocks.to_csv(tmp_path / "bm.csv", index=False)
    files = {"blocks": {"filename": "bm.csv", "b64": base64.b64encode((tmp_path / "bm.csv").read_bytes()).decode()}}
    app = App(tmp_path / "runs")
    res = app.run("cutoff_classes", {}, files)                         # form defaults: Au_gpt, Cu_pct, Zn_pct
    assert res["ok"], res["summary"]
    assert any("Au_gpt read as Au_ppm" in s for s in res["summary"])
    res = app.run("cutoff_classes", {"ore": "Zn_pct=1", "mineralised": "Zn_pct=0.3"}, files)
    assert not res["ok"] and "grade columns are: Au_ppm, Ag_ppm" in res["summary"][0]


def test_ore_rule_finds_the_ppm_twin(tmp_path):
    blocks = pd.DataFrame({"x": [0.0, 10.0, 20.0], "y": 0.0, "z": 0.0, "dx": 10.0, "dy": 10.0, "dz": 5.0,
                           "Au_ppm": [2.0, 3.0, 0.05]})
    blocks.to_csv(tmp_path / "bm.csv", index=False)
    files = {"blocks": {"filename": "bm.csv", "b64": base64.b64encode((tmp_path / "bm.csv").read_bytes()).decode()}}
    res = App(tmp_path / "runs").run("ore_map", {"crs": "DEMO_GRID", "min_width": 5}, files)   # rule: Au_gpt >= 1
    assert res["ok"], res["summary"]
    assert res["summary"][0] == "Au_gpt read as Au_ppm (ppm = g/t)" and "rule: Au_ppm >= 1" in res["summary"][1]


def test_every_task_runs_on_the_demo_database(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "DEMO_MINE", DEMO_MINE)
    app = App(tmp_path / "runs")
    st = app.connect_demo()
    assert st["ok"] and st["demo"] and len(st["tables"]) >= 20
    assert app.source_options()["recent"] == []                       # the demo is not a "recent" database
    for rid in [r.id for r in RECIPES if not r.planned and r.public()["has_db"]]:
        res = app.run(rid, {}, {}, use_source=True)
        assert res["ok"], (rid, res.get("summary") or res.get("error"))
    res = app.run("ore_map", {"rule": "Au_gpt >= 1", "crs": "", "min_width": "10"}, {}, use_source=True)
    assert res["ok"], res["summary"]                                   # an empty field keeps the demo setting


def test_demo_database_without_the_demo_mine(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "DEMO_MINE", tmp_path / "not_installed")
    app = App(tmp_path / "runs")
    st = app.connect_demo()
    assert st["ok"] and set(st["tables"]) == {"collar", "survey", "interval", "qaqc_assays", "qaqc_certificates"}
    assert app.run("desurvey", {}, {}, use_source=True)["ok"]
    res = app.run("kriging", {}, {}, use_source=True)
    assert not res["ok"] and "no table 'gc_composites'" in res["error"]


def test_coordinate_system_comes_from_the_database_collars(tmp_path):
    import sqlite3

    db = tmp_path / "mine.sqlite"
    con = sqlite3.connect(db)
    pd.DataFrame({"hole_id": ["H1"], "x": [0.0], "y": [0.0], "z": [10.0], "depth": [20.0],
                  "crs": ["EPSG:32638"]}).to_sql("collar", con, index=False)
    pd.DataFrame({"hole_id": ["H1"], "depth": [0.0], "azimuth": [0.0], "dip": [-90.0]}).to_sql("survey", con,
                                                                                               index=False)
    pd.DataFrame({"hole_id": ["H1"], "from_m": [0.0], "to_m": [1.0]}).to_sql("interval", con, index=False)
    con.commit()
    con.close()
    blocks = pd.DataFrame({"x": [0.0, 10.0], "y": 0.0, "z": 0.0, "dx": 10.0, "dy": 10.0, "dz": 5.0,
                           "Au_gpt": [2.0, 3.0]})
    blocks.to_csv(tmp_path / "bm.csv", index=False)
    files = {"blocks": {"filename": "bm.csv", "b64": base64.b64encode((tmp_path / "bm.csv").read_bytes()).decode()}}
    app = App(tmp_path / "runs")
    assert app.connect_source(kind="sqlite", target=str(db))["ok"]
    res = app.run("ore_map", {"crs": "", "min_width": "5"}, files, use_source=True)
    assert res["ok"] and res["summary"][0] == "coordinate system EPSG:32638 taken from the database collars"
    assert not app.run("ore_map", {"crs": "", "min_width": "5"}, files)["ok"]   # without the database: asked for


def test_template_tables_are_written_as_templates(tmp_path):
    from minegeo.production import read_template

    df = pd.DataFrame({"date": ["2026-01-05"], "stockpile_id": ["SP1"], "movement": ["IN"], "counterpart_id": ["B1"],
                       "material_class": ["LG"], "tonnes_dry": [100.0], "Au_gpt": [1.2]})
    server._write_template_table(df, "stockpile_template", tmp_path / "sp.xlsx")
    assert read_template(tmp_path / "sp.xlsx").table == "stockpile"
