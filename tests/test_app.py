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
