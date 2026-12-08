"""Every ``minegeo`` command end to end, with its exit codes: 0 done, 3 rows held / data errors, 4 failure."""

import sys
import types

import pandas as pd
import pytest
import yaml

from minegeo import __version__
from minegeo.cli import main
from minegeo.database import profile_from_catalog, save_profile

PROFILE = profile_from_catalog(
    [("tblSample", "SampleID", 1, "varchar", 20, None, None, "NO", None, 0, 0),
     ("tblSample", "HoleID", 2, "varchar", 20, None, None, "NO", None, 0, 0),
     ("tblSample", "From_m", 3, "float", None, 53, None, "NO", None, 0, 0),
     ("tblSample", "SampleType", 4, "varchar", 10, None, None, "YES", None, 0, 0),
     ("tblSample", "Load_Date", 5, "datetime", None, None, None, "YES", None, 0, 0)],
    [("tblSample", "SampleID")], [("tblSample", "SampleType", "tblLibType", "Code")],
    {"tblLibType.Code": ["RC", "CORE"]})

RECON = pd.DataFrame({
    "period": ["W1"] * 3 + ["W2"] * 3,
    "stage": ["resource", "gc", "mill"] * 2,
    "dry_t": [1000.0, 1050, 1020, 900, 950, 940],
    "Au": [1.5, 1.4, 1.35, 1.6, 1.5, 1.45],
})


def test_version(capsys):
    with pytest.raises(SystemExit) as e:
        main(["--version"])
    assert e.value.code == 0 and __version__ in capsys.readouterr().out


def test_no_command_is_a_usage_error():
    with pytest.raises(SystemExit) as e:
        main([])
    assert e.value.code == 2


def test_recon_factors_and_waterfall(tmp_path, capsys):
    RECON.to_csv(tmp_path / "t.csv", index=False)
    rc = main(["recon", str(tmp_path / "t.csv"), "--grade", "Au=g/t", "--factor", "F1=gc/resource",
               "--factor", "F2=mill/gc", "--stages", "resource,gc,mill", "--out", str(tmp_path / "o")])
    assert rc == 0
    res = pd.read_csv(tmp_path / "o" / "recon_factors.csv")
    assert set(res.factor) == {"F1", "F2"}
    assert (tmp_path / "o" / "recon_waterfall_Au.csv").exists()
    assert "waterfall Au" in capsys.readouterr().out


@pytest.mark.parametrize("args,msg", [
    (["--grade", "Au"], "NAME=VALUE"),
    (["--grade", "Au=g/t", "--factor", "F1=gc"], "ACTUAL/REFERENCE"),
])
def test_recon_bad_arguments(tmp_path, args, msg):
    RECON.to_csv(tmp_path / "t.csv", index=False)
    base = ["recon", str(tmp_path / "t.csv"), "--out", str(tmp_path / "o")]
    if "--factor" not in args:
        args = [*args, "--factor", "F1=gc/resource"]
    with pytest.raises(SystemExit, match=msg):
        main(base + args)


def test_processing_errors_have_exit_codes(tmp_path, capsys):
    RECON.to_csv(tmp_path / "t.csv", index=False)
    assert main(["recon", str(tmp_path / "t.csv"), "--grade", "Au=oz", "--factor", "F1=gc/resource",
                 "--out", str(tmp_path / "o")]) == 3                       # ValueError: unit
    assert "unit" in capsys.readouterr().err
    assert main(["recon", str(tmp_path / "missing.csv"), "--grade", "Au=g/t", "--factor", "F1=gc/resource",
                 "--out", str(tmp_path / "o")]) == 4                       # FileNotFoundError
    assert "FileNotFoundError" in capsys.readouterr().err


def test_validate_exit_codes(tmp_path):
    good = pd.DataFrame({"hole_id": ["A"], "x": [1.0], "y": [2.0], "z": [3.0], "depth": [10.0], "crs": ["EPSG:1"]})
    good.to_csv(tmp_path / "c.csv", index=False)
    assert main(["validate", str(tmp_path / "c.csv"), "--table", "collar", "--out", str(tmp_path / "v")]) == 0
    iv = pd.DataFrame({"hole_id": ["A", "Z"], "from_m": [0.0, 0], "to_m": [12.0, 1], "Au_gpt": [1.0, 1]})
    iv.to_csv(tmp_path / "i.csv", index=False)
    assert main(["validate", str(tmp_path / "i.csv"), "--table", "interval", "--collar", str(tmp_path / "c.csv"),
                 "--out", str(tmp_path / "v")]) == 3
    issues = pd.read_csv(tmp_path / "v" / "interval_issues.csv")
    assert {"unknown_hole", "beyond_end_of_hole"} <= set(issues.check)


def test_composite_without_coordinates(tmp_path):
    iv = pd.DataFrame({"hole_id": ["A"] * 4, "from_m": [0.0, 1, 2, 3], "to_m": [1.0, 2, 3, 4],
                       "Au_gpt": [1.0, 2, 3, 4], "domain": ["ox", "ox", "fr", "fr"]})
    iv.to_csv(tmp_path / "i.csv", index=False)
    assert main(["composite", str(tmp_path / "i.csv"), "--length", "2", "--residual", "keep",
                 "--out", str(tmp_path / "o")]) == 0
    comps = pd.read_csv(tmp_path / "o" / "composites.csv")
    assert comps.Au_gpt.tolist() == [1.5, 3.5] and list(comps.domain) == ["ox", "fr"]
    assert main(["composite", str(tmp_path / "i.csv"), "--length", "4", "--no-domain",
                 "--out", str(tmp_path / "o2")]) == 0
    assert pd.read_csv(tmp_path / "o2" / "composites.csv").Au_gpt.tolist() == [2.5]


def test_db_template_check_and_export(tmp_path, capsys):
    prof = save_profile(PROFILE, tmp_path / "p.yaml")
    assert main(["db-template", "--profile", str(prof), "--table", "tblSample", "--exclude", "Load_Date",
                 "--out", str(tmp_path / "t")]) == 0
    assert (tmp_path / "t" / "tblSample_import_template.xlsx").exists()

    rows = pd.DataFrame({"SampleID": ["S1", "S2"], "HoleID": ["H1", None], "From_m": [0.0, 1],
                         "SampleType": ["RC", "XX"]})
    rows.to_csv(tmp_path / "rows.csv", index=False)
    assert main(["db-check", str(tmp_path / "rows.csv"), "--profile", str(prof), "--table", "tblSample",
                 "--out", str(tmp_path / "chk")]) == 0
    assert "held" in capsys.readouterr().out.lower()

    mg = pd.DataFrame({"sample_id": ["S1", "S2"], "hole_id": ["H1", "H1"], "from_m": [0.0, 1], "kind": ["rc", "dd"]})
    mg.to_csv(tmp_path / "mg.csv", index=False)
    mapping = {"table": "tblSample",
               "columns": {"SampleID": "sample_id", "HoleID": "hole_id", "From_m": "from_m", "SampleType": "kind"},
               "values": {"SampleType": {"rc": "RC", "dd": "CORE"}}}
    (tmp_path / "m.yaml").write_text(yaml.safe_dump(mapping), encoding="utf-8")
    base = ["db-export", str(tmp_path / "mg.csv"), "--mapping", str(tmp_path / "m.yaml"), "--profile", str(prof)]
    assert main([*base, "--out", str(tmp_path / "e1")]) == 0
    assert main([*base, "--set", "SampleType=XX", "--out", str(tmp_path / "e2")]) == 3     # unknown code held
    with pytest.raises(SystemExit, match="NAME=VALUE"):                                     # bad --set
        main([*base, "--set", "SampleType", "--out", str(tmp_path / "e3")])
    assert main(["db-export", str(tmp_path / "mg.csv"), "--mapping", str(tmp_path / "m.yaml"),
                 "--out", str(tmp_path / "e4")]) == 0                                       # no profile: no check


def test_template_with_elements_and_check_of_each_table(tmp_path, capsys):
    assert main(["template", "all", "--element", "Au=g/t", "--element", "Cu=%", "--no-example",
                 "--out", str(tmp_path)]) == 0
    assert len(list(tmp_path.glob("minegeo_*_template.xlsx"))) == 4
    assert main(["template", "met_balance", "--out", str(tmp_path / "ex")]) == 0
    f = tmp_path / "ex" / "minegeo_met_balance_template.xlsx"
    assert main(["prod-check", str(f), "--sheet", "Example", "--out", str(tmp_path / "chk")]) == 0
    assert (tmp_path / "chk" / "met_balance_recovery.csv").exists()
    assert main(["template", "movements", "--out", str(tmp_path / "mv")]) == 0
    f = tmp_path / "mv" / "minegeo_movements_template.xlsx"
    assert main(["prod-check", str(f), "--sheet", "Example", "--out", str(tmp_path / "chk2")]) == 0
    assert "ready:" in capsys.readouterr().out


def test_prod_check_holds_bad_rows(tmp_path):
    assert main(["template", "stockpile", "--out", str(tmp_path)]) == 0
    f = tmp_path / "minegeo_stockpile_template.xlsx"
    ex = pd.read_excel(f, sheet_name="Example")
    ex.loc[0, ex.columns[0]] = None                                    # first key column emptied
    bad = tmp_path / "bad.xlsx"
    with pd.ExcelWriter(bad) as xw:
        ex.to_excel(xw, sheet_name="Data", index=False)
    assert main(["prod-check", str(bad), "--table", "stockpile", "--out", str(tmp_path / "chk")]) == 3


def test_app_command_starts_the_server(monkeypatch):
    seen = {}
    import minegeo.app as app_mod

    monkeypatch.setattr(app_mod, "serve", lambda **kw: seen.update(kw))
    assert main(["app", "--port", "8599", "--no-browser", "--idle", "1"]) == 0
    assert seen == {"port": 8599, "runs_dir": None, "open_browser": False, "idle_minutes": 1.0}


def test_db_profile_connects_read_only(monkeypatch, tmp_path):
    calls = {}

    class Cur:
        def execute(self, sql, params=()):
            self.rows = ([("tblHole", "HoleID", 1, "varchar", 20, None, None, "NO", None, 0, 0)]
                         if "COLUMNS" in sql else [("tblHole", "HoleID")] if "PRIMARY" in sql else [])
            return self

        def fetchall(self):
            return self.rows

    class Conn:
        def cursor(self):
            return Cur()

        def close(self):
            calls["closed"] = True

    def connect(dsn, **kw):
        calls.update(dsn=dsn, **kw)
        return Conn()

    monkeypatch.setitem(sys.modules, "pyodbc", types.SimpleNamespace(connect=connect))
    out = tmp_path / "p.yaml"
    assert main(["db-profile", "--server", "srv", "--database", "db", "--table", "tblHole", "--out", str(out)]) == 0
    assert calls["readonly"] is True and calls["closed"] and "Trusted_Connection=yes" in calls["dsn"]
    assert yaml.safe_load(out.read_text(encoding="utf-8"))["tables"]["tblHole"]["primary_key"] == ["HoleID"]
