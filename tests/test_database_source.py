"""Reading MineGeo tables from a database: SQLite and DuckDB files, Access and ODBC through a stand-in pyodbc."""

import sqlite3
import sys
import types

import pandas as pd
import pytest
import yaml

from minegeo.app import App
from minegeo.cli import main
from minegeo.database.source import bind_params, check_select, load_source, read_source, source_from_dict

COLLAR = pd.DataFrame({"HoleID": ["H1", "H2", "X9"], "East": [100.0, 140.0, 0.0], "North": [500.0, 500.0, 0.0],
                       "RL": [50.0, 51.0, 0.0], "MaxDepth": [40.0, 30.0, 10.0], "proj": ["P1", "P1", "P2"]})
SURVEY = pd.DataFrame({"HoleID": ["H1", "H1", "H2"], "Depth": [0.0, 40.0, 0.0], "Az": [90.0, 92.0, 270.0],
                       "Dip": [-60.0, -58.0, -70.0], "proj": ["P1", "P1", "P1"]})
SAMPLES = pd.DataFrame({"HoleID": ["H1"] * 4 + ["H2"] * 2, "FromM": [0.0, 1.0, 2.0, 3.0, 0.0, 1.0],
                        "ToM": [1.0, 2.0, 3.0, 4.0, 1.0, 2.0], "SampleID": [f"S{i}" for i in range(6)],
                        "proj": ["P1"] * 6})
ASSAYS = pd.DataFrame({"SampleID": ["S0", "S1", "S2", "S4"], "Au": [0.5, 2.5, 1.0, 0.2]})

SPEC = {
    "name": "Test mine",
    "params": {"project": "P1"},
    "tables": {
        "collar": {"from": "holes", "where": "proj = :project",
                   "columns": {"hole_id": "HoleID", "x": "East", "y": "North", "z": "RL", "depth": "MaxDepth"},
                   "constants": {"crs": "EPSG:32633"}},
        "survey": {"from": "surveys", "where": "proj = :project",
                   "columns": {"hole_id": "HoleID", "depth": "Depth", "azimuth": "Az", "dip": "Dip"}},
        "interval": {"query": "SELECT s.HoleID, s.FromM, s.ToM, s.SampleID, a.Au FROM samples s "
                              "LEFT JOIN assays a ON a.SampleID = s.SampleID WHERE s.proj = :project "
                              "ORDER BY s.HoleID, s.FromM",
                     "columns": {"hole_id": "HoleID", "from_m": "FromM", "to_m": "ToM", "sample_id": "SampleID",
                                 "Au_ppm": "Au"}},
    },
}


def _fill(con):
    for name, df in (("holes", COLLAR), ("surveys", SURVEY), ("samples", SAMPLES), ("assays", ASSAYS)):
        if isinstance(con, sqlite3.Connection):
            df.to_sql(name, con, index=False)
        else:
            con.register(f"_{name}", df)
            con.execute(f"CREATE TABLE {name} AS SELECT * FROM _{name}")


def _source_file(tmp_path, kind, db_name):
    spec = {**SPEC, "database": {"kind": kind, "path": db_name}}
    path = tmp_path / "source.yaml"
    path.write_text(yaml.safe_dump(spec, sort_keys=False), encoding="utf-8")
    return path


@pytest.fixture
def sqlite_source(tmp_path):
    con = sqlite3.connect(tmp_path / "mine.sqlite")
    _fill(con)
    con.commit()
    con.close()
    return _source_file(tmp_path, "sqlite", "mine.sqlite")


def _check_tables(tables, issues):
    assert list(tables) == ["collar", "survey", "interval"]
    c, s, i = tables["collar"], tables["survey"], tables["interval"]
    assert c["hole_id"].tolist() == ["H1", "H2"] and (c["crs"] == "EPSG:32633").all()      # X9 is project P2
    assert list(c.columns[:5]) == ["hole_id", "x", "y", "z", "depth"] and "proj" not in c.columns
    assert len(s) == 3 and list(s.columns) == ["hole_id", "depth", "azimuth", "dip"]
    assert i["Au_ppm"].tolist()[:3] == [0.5, 2.5, 1.0] and pd.isna(i["Au_ppm"].iloc[3])     # missing stays missing
    assert not (issues["level"] == "error").any()


def test_reads_sqlite_file(sqlite_source):
    _check_tables(*read_source(sqlite_source))


def test_reads_duckdb_file(tmp_path):
    duckdb = pytest.importorskip("duckdb")
    con = duckdb.connect(str(tmp_path / "mine.duckdb"))
    _fill(con)
    con.close()
    _check_tables(*read_source(_source_file(tmp_path, "duckdb", "mine.duckdb")))


def test_params_override_and_one_table(sqlite_source):
    tables, _ = read_source(sqlite_source, ["collar"], {"project": "P2"})
    assert list(tables) == ["collar"] and tables["collar"]["hole_id"].tolist() == ["X9"]


def test_contract_problems_come_back_as_issues(tmp_path):
    con = sqlite3.connect(tmp_path / "bad.sqlite")
    _fill(con)
    con.execute("UPDATE samples SET ToM = 0.5 WHERE SampleID = 'S1'")      # to above from
    con.commit()
    con.close()
    _, issues = read_source(_source_file(tmp_path, "sqlite", "bad.sqlite"))
    assert {"from_not_below_to"} <= set(issues["check"]) and set(issues["table"]) == {"interval"}


def test_the_database_is_opened_read_only(sqlite_source):
    src = load_source(sqlite_source)
    src.tables["collar"] = {"query": "SELECT * FROM holes WHERE HoleID IN (SELECT HoleID FROM holes)"}
    read_source(src, ["collar"])                                            # reading works ...
    con = sqlite3.connect(sqlite_source.parent / "mine.sqlite")
    assert con.execute("SELECT COUNT(*) FROM holes").fetchone()[0] == 3     # ... and nothing changed
    con.close()


@pytest.mark.parametrize("sql", ["DELETE FROM holes", "SELECT 1; DROP TABLE holes", "UPDATE holes SET RL = 0",
                                 "WITH x AS (SELECT 1) INSERT INTO holes SELECT * FROM x", "PRAGMA table_info(holes)",
                                 "SELECT * INTO copy FROM holes", "ATTACH 'x.db' AS x", ""])
def test_only_single_select_statements_are_run(sql):
    with pytest.raises(ValueError):
        check_select(sql)


def test_words_inside_quotes_and_comments_do_not_count():
    assert check_select("SELECT 'drop table' AS note, \"delete\" FROM t -- update\n")
    assert check_select("SELECT REPLACE(name, 'a', 'b') FROM t;")


def test_named_parameters_become_placeholders():
    sql, values = bind_params("SELECT * FROM t WHERE a = :x AND b = ':y' AND c = :x AND t > '10:30'", {"x": 1})
    assert sql == "SELECT * FROM t WHERE a = ? AND b = ':y' AND c = ? AND t > '10:30'" and values == [1, 1]
    with pytest.raises(ValueError, match="missing"):
        bind_params("SELECT * FROM t WHERE a = :missing", {})


@pytest.mark.parametrize("spec,match", [
    ({"database": {"kind": "oracle", "path": "x"}, "tables": {"collar": {"from": "t"}}}, "kind"),
    ({"database": {"kind": "sqlite"}, "tables": {"collar": {"from": "t"}}}, "path"),
    ({"database": {"kind": "odbc"}, "tables": {"collar": {"from": "t"}}}, "connection"),
    ({"database": {"kind": "sqlite", "path": "x"}}, "no tables"),
    ({"database": {"kind": "sqlite", "path": "x"}, "tables": {"my table": {"from": "t"}}}, "table name"),
    ({"database": {"kind": "sqlite", "path": "x"}, "tables": {"collar": {"columns": {}}}}, "from"),
])
def test_bad_source_files_say_what_is_wrong(spec, match):
    with pytest.raises(ValueError, match=match):
        source_from_dict(spec)


def test_missing_file_and_missing_column(tmp_path, sqlite_source):
    with pytest.raises(ValueError, match="not found"):
        read_source(_source_file(tmp_path / "..", "sqlite", "nothing_here.sqlite"))
    src = load_source(sqlite_source)
    src.tables["collar"]["columns"]["x"] = "Easting"
    with pytest.raises(ValueError, match="Easting"):
        read_source(src, ["collar"])


class _FakeCursor:
    def __init__(self, log):
        self.log, self.description = log, None

    def execute(self, sql, values):
        self.log.append((sql, list(values)))
        self.description = [("HoleID",), ("East",), ("North",), ("RL",), ("MaxDepth",)]
        self.rows = [("H1", 100.0, 500.0, 50.0, 40.0)]

    def fetchall(self):
        return self.rows


class _FakeConnection:
    def __init__(self, log):
        self.log = log

    def cursor(self):
        return _FakeCursor(self.log)

    def close(self):
        self.log.append("closed")


@pytest.mark.parametrize("kind", ["access", "odbc"])
def test_access_and_odbc_connect_read_only_with_brackets(tmp_path, monkeypatch, kind):
    log, calls = [], []

    def connect(conn_str, **kw):
        calls.append((conn_str, kw))
        return _FakeConnection(log)

    monkeypatch.setitem(sys.modules, "pyodbc", types.SimpleNamespace(connect=connect))
    (tmp_path / "mine.accdb").write_bytes(b"")
    db = {"kind": "access", "path": "mine.accdb"} if kind == "access" else \
        {"kind": "odbc", "connection": "DRIVER={Some Driver};SERVER=srv;DATABASE=db;Trusted_Connection=yes"}
    spec = {"database": db, "params": {"project": "P1"},
            "tables": {"collar": {**SPEC["tables"]["collar"], "from": "dbo.holes"}}}
    src = source_from_dict(spec, base=tmp_path)
    tables, _ = read_source(src)
    conn_str, kw = calls[0]
    assert kw.get("readonly") is True
    if kind == "access":
        assert "Microsoft Access Driver (*.mdb, *.accdb)" in conn_str and "ReadOnly=1" in conn_str
    sql, values = log[0]
    assert sql.startswith("SELECT [HoleID], [East], [North], [RL], [MaxDepth] FROM dbo.holes WHERE proj = ?")
    assert values == ["P1"] and log[-1] == "closed"
    assert tables["collar"]["hole_id"].tolist() == ["H1"]
    assert src.describe() in ("mine.accdb (access)", "ODBC connection (odbc)")
    assert "srv" not in src.describe()                                     # the connection string is never shown


def test_cli_db_read(sqlite_source, tmp_path):
    out = tmp_path / "out"
    assert main(["db-read", str(sqlite_source), "--out", str(out)]) == 0
    assert {p.name for p in out.iterdir()} == {"collar.csv", "survey.csv", "interval.csv", "source_issues.csv"}
    assert main(["db-read", str(sqlite_source), "--table", "collar", "--set", "project=P2",
                 "--out", str(tmp_path / "p2")]) == 0
    assert pd.read_csv(tmp_path / "p2" / "collar.csv")["hole_id"].tolist() == ["X9"]


def test_app_connects_and_runs_on_the_database(sqlite_source, tmp_path):
    app = App(tmp_path / "runs")
    assert app.source_status() == {"connected": False}
    assert not app.run("desurvey", {}, {}, use_source=True)["ok"]           # nothing connected yet
    st = app.connect_source(str(sqlite_source))
    assert st["ok"] and st["counts"] == {"collar": 2, "survey": 3, "interval": 6} and st["params"] == {"project": "P1"}
    res = app.run("desurvey", {}, {}, use_source=True)
    assert res["ok"] and res["database"].startswith("Test mine")
    assert "hole_traces.csv" in res["files"]
    res = app.run("db_read", {}, {})
    assert res["ok"] and {"collar.csv", "survey.csv", "interval.csv"} <= set(res["files"])
    again = App(tmp_path / "runs").source_status()                         # remembered between app starts
    assert again["connected"] and again["path"] == str(sqlite_source.resolve())
    assert not app.connect_source(str(tmp_path / "nope.yaml"))["ok"]
    assert app.disconnect_source() == {"ok": True, "connected": False}
    assert not App(tmp_path / "runs").source_status()["connected"]


def test_app_picker_connects_by_type_file_and_layout(tmp_path):
    db = tmp_path / "standard.sqlite"                                      # tables already in MineGeo names
    con = sqlite3.connect(db)
    COLLAR.rename(columns={"HoleID": "hole_id", "East": "x", "North": "y", "RL": "z", "MaxDepth": "depth"}) \
        .assign(crs="EPSG:32633").to_sql("collar", con, index=False)
    SURVEY.rename(columns={"HoleID": "hole_id", "Depth": "depth", "Az": "azimuth", "Dip": "dip"}) \
        .to_sql("survey", con, index=False)
    SAMPLES.rename(columns={"HoleID": "hole_id", "FromM": "from_m", "ToM": "to_m"}).to_sql("interval", con, index=False)
    con.commit()
    con.close()
    app = App(tmp_path / "MineGeo" / "runs")
    opts = app.source_options()
    assert [k["id"] for k in opts["kinds"]] == ["duckdb", "sqlite", "access", "odbc", "file"]
    assert opts["layouts"][0]["id"] == "standard" and opts["recent"] == []
    st = app.connect_source(kind="sqlite", target=str(db), layout="standard")
    assert st["ok"] and st["counts"] == {"collar": 3, "survey": 3, "interval": 6}
    assert st["picked"] == {"kind": "sqlite", "target": str(db), "layout": "standard"}
    assert app.run("desurvey", {}, {}, use_source=True)["ok"]

    layouts = tmp_path / "MineGeo" / "layouts"                             # a user's own layout appears in the list
    layouts.mkdir()
    (layouts / "my_site.yaml").write_text(yaml.safe_dump({k: v for k, v in SPEC.items() if k != "database"},
                                                         sort_keys=False), encoding="utf-8")
    assert [x["name"] for x in app.source_options()["layouts"]][1] == "Test mine"
    con = sqlite3.connect(tmp_path / "site.sqlite")
    _fill(con)
    con.commit()
    con.close()
    st = app.connect_source(kind="sqlite", target=str(tmp_path / "site.sqlite"), layout=str(layouts / "my_site.yaml"),
                            params={"project": "P2"})
    assert st["ok"] and st["counts"]["collar"] == 1 and st["params"] == {"project": "P2"}
    recent = app.source_options()["recent"]
    assert len(recent) == 2 and recent[0]["layout"].endswith("my_site.yaml")
    assert recent[0]["params"] == {"project": "P2"}
    assert not app.connect_source(kind="sqlite", target="")["ok"]
    assert not app.connect_source(kind="sqlite", target=str(db), layout=str(layouts / "missing.yaml"))["ok"]


def test_odbc_picker_turns_a_data_source_name_into_a_connection(tmp_path, monkeypatch):
    log, calls = [], []
    monkeypatch.setitem(sys.modules, "pyodbc", types.SimpleNamespace(
        connect=lambda s, **kw: calls.append(s) or _FakeConnection(log), dataSources=lambda: {"MineDB": "SQL Server"}))
    app = App(tmp_path / "runs")
    assert app.source_options()["dsns"] == ["MineDB"]
    layout = tmp_path / "collar_only.yaml"
    layout.write_text(yaml.safe_dump({"params": {"project": "P1"}, "tables": {"collar": SPEC["tables"]["collar"]}}),
                      encoding="utf-8")
    st = app.connect_source(kind="odbc", target="MineDB", layout=str(layout))
    assert st["ok"] and calls and set(calls) == {"DSN=MineDB"} and st["counts"] == {"collar": 1}


def test_app_leaves_out_a_table_that_cannot_be_read(sqlite_source, tmp_path):
    spec = yaml.safe_load(sqlite_source.read_text(encoding="utf-8"))
    spec["tables"]["blocks"] = {"from": "no_such_table"}
    spec["database"]["path"] = str(sqlite_source.parent / "mine.sqlite")
    src = tmp_path / "with_bad_table.yaml"
    src.write_text(yaml.safe_dump(spec, sort_keys=False), encoding="utf-8")
    app = App(tmp_path / "runs")
    st = app.connect_source(str(src))
    assert st["ok"] and set(st["tables"]) == {"collar", "survey", "interval"}
    assert list(st["skipped"]) == ["blocks"] and "no_such_table" in st["skipped"]["blocks"]
    assert app.run("desurvey", {}, {}, use_source=True)["ok"]
    spec["tables"] = {"collar": {"from": "nothing_here"}}
    src.write_text(yaml.safe_dump(spec, sort_keys=False), encoding="utf-8")
    bad = app.connect_source(str(src))
    assert not bad["ok"] and "Could not read any table" in bad["error"]
