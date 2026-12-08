"""Broken, incomplete or inconsistent inputs must give a clear issue or a clear error - never a silent result."""

import numpy as np
import pandas as pd
import pytest

from minegeo.blockmodel import composite
from minegeo.blockmodel.kriging import kriging, parse_variogram
from minegeo.core.contract import validate
from minegeo.core.drillhole import add_xyz
from minegeo.database import build_profile
from minegeo.reconciliation import reconcile
from minegeo.survey.surfaces import read_surface

COLLAR = pd.DataFrame({"hole_id": ["A", "B", "C"], "x": [0.0, 10, 20], "y": 0.0, "z": 100.0,
                       "depth": [50.0, 50, 50], "crs": ["EPSG:32633", "EPSG:32633", "EPSG:32634"]})


def _checks(issues):
    return set(issues["check"])


# --- data contract ---------------------------------------------------------------------------------------------

def test_missing_columns_are_listed_not_raised():
    issues = validate(pd.DataFrame({"hole_id": ["A"]}), "collar")
    assert set(issues.loc[issues.check == "missing_column", "column"]) == {"x", "y", "z", "depth", "crs"}


def test_duplicate_holes_mixed_crs_and_negative_depth():
    bad = COLLAR.copy()
    bad.loc[1, "hole_id"] = "A"
    bad.loc[0, "depth"] = -5
    issues = validate(bad, "collar")
    assert {"duplicate_hole", "mixed_crs", "out_of_range"} <= _checks(issues)
    assert issues.loc[issues.check == "mixed_crs", "row"].tolist() == [2]
    assert ">= 0" in issues.loc[issues.check == "out_of_range", "message"].iloc[0]


def test_crs_spelling_differences_are_not_mixed():
    ok = COLLAR.copy()
    ok["crs"] = ["EPSG:32633", " epsg:32633", "EPSG:32633 "]
    assert "mixed_crs" not in _checks(validate(ok, "collar"))


def test_text_in_number_columns_and_empty_required_values():
    bad = COLLAR.astype({"x": object}).copy()
    bad.loc[0, "x"] = "12,5"
    bad.loc[1, "crs"] = ""
    assert {"not_number", "missing_value"} <= _checks(validate(bad, "collar"))


def test_interval_overlap_inverted_unknown_hole_and_impossible_grades():
    iv = pd.DataFrame({"hole_id": ["A", "A", "A", "Z"], "from_m": [0.0, 5, 4, 0], "to_m": [5.0, 4, 8, 2],
                       "Au_gpt": [1.0, -1, np.nan, 2], "Cu_pct": [1.0, 1, 1, 150]})
    checks = _checks(validate(iv, "interval", COLLAR))
    assert {"overlap", "from_not_below_to", "unknown_hole", "out_of_range"} <= checks


def test_survey_beyond_end_of_hole_and_duplicate_depths():
    sv = pd.DataFrame({"hole_id": ["A", "A", "A"], "depth": [0.0, 60, 60], "azimuth": [400.0, 0, 0],
                       "dip": [-60.0, -60, -60]})
    checks = _checks(validate(sv, "survey", COLLAR))
    assert {"beyond_end_of_hole", "duplicate_survey", "out_of_range"} <= checks


def test_unusable_collar_is_reported_not_a_crash():
    iv = pd.DataFrame({"hole_id": ["A"], "from_m": [0.0], "to_m": [1.0], "Au_gpt": [1.0]})
    issues = validate(iv, "interval", COLLAR[["hole_id", "x"]])
    assert "collar_unusable" in _checks(issues)


# --- compositing and desurvey ----------------------------------------------------------------------------------

def test_composite_flags_overlaps_and_inverted_intervals():
    iv = pd.DataFrame({"hole_id": ["A", "A", "A"], "from_m": [0.0, 1, 6], "to_m": [2.0, 3, 5],
                       "Au_gpt": [1.0, 2, 3]})
    _, issues = composite(iv, 2)
    assert set(issues["check"]) == {"overlap", "bad_interval"}
    assert (issues["level"] == "error").all()


def test_composite_needs_its_key_columns():
    with pytest.raises(ValueError, match="to_m"):
        composite(pd.DataFrame({"hole_id": ["A"], "from_m": [0.0], "Au_gpt": [1.0]}), 2)


def test_composite_of_nothing_is_empty():
    comps, issues = composite(pd.DataFrame({"hole_id": [], "from_m": [], "to_m": [], "Au_gpt": []}), 2)
    assert comps.empty and issues.empty


def test_missing_grades_are_not_zero():
    iv = pd.DataFrame({"hole_id": ["A", "A"], "from_m": [0.0, 1], "to_m": [1.0, 2], "Au_gpt": [4.0, np.nan]})
    comps, _ = composite(iv, 2, min_coverage=0.5)
    assert comps["Au_gpt"].iloc[0] == pytest.approx(4.0)        # not (4 + 0) / 2


def test_desurvey_reports_holes_without_collar_or_survey():
    comps = pd.DataFrame({"hole_id": ["A", "Z"], "from_m": [0.0, 0], "to_m": [2.0, 2], "Au_gpt": [1.0, 2]})
    sv = pd.DataFrame({"hole_id": ["B"], "depth": [0.0], "azimuth": [0.0], "dip": [-60.0]})
    out, issues = add_xyz(comps, COLLAR, sv)
    assert len(out) == 2 and not issues.empty
    assert out.loc[out.hole_id == "Z", ["x", "y", "z"]].isna().all(axis=None)


# --- kriging ---------------------------------------------------------------------------------------------------

MODEL = parse_variogram("nugget=0.2; sph 0.8 40/40/40")
BLOCK = pd.DataFrame({"x": [0.0], "y": [0.0], "z": [0.0], "dx": [5.0], "dy": [5.0], "dz": [5.0]})


def test_kriging_without_samples_leaves_blocks_empty():
    got = kriging(BLOCK, pd.DataFrame({"x": [], "y": [], "z": [], "Au_gpt": []}), MODEL, ["Au_gpt"])
    assert got["Au_gpt"].isna().all() and int(got["n_samples"].iloc[0]) == 0


def test_kriging_ignores_missing_grades():
    s = pd.DataFrame({"x": [1.0, 2, 3, 4], "y": 0.0, "z": 0.0, "Au_gpt": np.nan})
    assert kriging(BLOCK, s, MODEL, ["Au_gpt"])["Au_gpt"].isna().all()


def test_kriging_survives_duplicate_sample_locations():
    s = pd.DataFrame({"x": [1.0, 1, 1, 1, 2], "y": 0.0, "z": 0.0, "Au_gpt": [1.0, 2, 3, 4, 5]})
    got = kriging(BLOCK, s, MODEL, ["Au_gpt"])
    assert np.isfinite(got["Au_gpt"].iloc[0]) and 1.0 <= got["Au_gpt"].iloc[0] <= 5.0


def test_kriging_names_missing_columns():
    with pytest.raises(ValueError, match="Au_gpt"):
        kriging(BLOCK, pd.DataFrame({"x": [1.0], "y": [0.0], "z": [0.0]}), MODEL, ["Au_gpt"])
    with pytest.raises(ValueError, match="dx"):
        kriging(BLOCK.drop(columns="dx"), pd.DataFrame({"x": [1.0], "y": 0.0, "z": 0.0, "Au_gpt": 1.0}), MODEL)


# --- surfaces --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name,content,match", [
    ("binary.dxf", b"AutoCAD Binary DXF\r\n\x1a\x00" + bytes(range(256)), "ASCII DXF"),
    ("short.xyz", b"1 2 3\n4 5\n", "x, y, z"),
    ("empty.asc", b"", "ESRI ASCII"),
    ("cut.asc", b"ncols 2\nnrows 2\nxllcorner 0\nyllcorner 0\ncellsize 1\n1 2\n", "cut short"),
    ("pit.abc", b"1 2 3\n", "unsupported"),
])
def test_bad_surface_files_say_what_is_wrong(tmp_path, name, content, match):
    p = tmp_path / name
    p.write_bytes(content)
    with pytest.raises(ValueError, match=match):
        read_surface(p)


def test_missing_surface_file(tmp_path):
    with pytest.raises(FileNotFoundError):
        read_surface(tmp_path / "nothing.xyz")


def test_ascii_grid_nodata_becomes_missing(tmp_path):
    p = tmp_path / "g.asc"
    p.write_text("ncols 2\nnrows 2\nxllcorner 0\nyllcorner 0\ncellsize 10\nNODATA_value -9999\n"
                 "100 -9999\n102 103\n", encoding="utf-8")
    pts = read_surface(p)
    assert len(pts) == 4 and pts["z"].isna().sum() == 1                # the grid stays regular; no fake -9999
    assert pts["z"].dropna().between(100, 103).all()


# --- reconciliation --------------------------------------------------------------------------------------------

TABLE = pd.DataFrame({"period": ["P1", "P1"], "stage": ["gc", "mill"], "dry_t": [100.0, 95], "Au": [1.2, 1.1]})


def test_missing_stage_is_unavailable_not_zero():
    res = reconcile(TABLE, {"Au": "g/t"}, {"F2": ("mill", "reserve")})
    assert res["status"].str.startswith("unavailable").all()
    assert res[["tonnage_factor", "grade_factor", "metal_factor"]].isna().all(axis=None)


def test_bad_grade_unit_and_missing_grade_column():
    with pytest.raises(ValueError, match="unit"):
        reconcile(TABLE, {"Au": "oz"}, {"F2": ("mill", "gc")})
    with pytest.raises(KeyError, match="Cu"):
        reconcile(TABLE, {"Cu": "%"}, {"F2": ("mill", "gc")})


# --- database profile with a fake read-only connection ---------------------------------------------------------

class _FakeCursor:
    """Answers the catalog queries of build_profile from canned rows; records every SQL statement."""

    def __init__(self, columns, pks, fks, code_rows, sql_log):
        self.columns, self.pks, self.fks, self.code_rows, self.sql = columns, pks, fks, code_rows, sql_log
        self._rows: list = []

    def execute(self, sql, params=()):
        self.sql.append(sql)
        params = list(params)
        if "INFORMATION_SCHEMA.COLUMNS" in sql:
            self._rows = [r for r in self.columns if r[0] in params]
        elif "PRIMARY KEY" in sql:
            self._rows = [r for r in self.pks if r[0] in params]
        elif "sys.foreign_keys" in sql:
            self._rows = [r for r in self.fks if r[0] in params]
        elif sql.startswith("SELECT COUNT(*)"):
            table = sql.split("[")[1].split("]")[0]
            self._rows = [(len(self.code_rows.get(table, [])),)]
        else:
            table = sql.split("FROM [")[1].split("]")[0]
            self._rows = [(c,) for c in self.code_rows.get(table, [])]
        return self

    def fetchall(self):
        return list(self._rows)

    def fetchone(self):
        return self._rows[0]


class _FakeConnection:
    def __init__(self, **kw):
        self.sql: list[str] = []
        self.kw = kw

    def cursor(self):
        return _FakeCursor(sql_log=self.sql, **self.kw)


CATALOG = dict(
    columns=[("tblHole", "HoleID", 1, "varchar", 20, None, None, "NO", None, 0, 0),
             ("tblHole", "Type", 2, "varchar", 10, None, None, "YES", None, 0, 0),
             ("tblHole", "Driller", 3, "varchar", 30, None, None, "YES", None, 0, 0)],
    pks=[("tblHole", "HoleID")],
    fks=[("tblHole", "Type", "libType", "Code"), ("tblHole", "Driller", "libDriller", "Name")],
    code_rows={"libType": ["RC", "DD"], "libDriller": [f"D{i}" for i in range(50)]},
)


def test_build_profile_reads_catalog_and_only_selects():
    conn = _FakeConnection(**CATALOG)
    prof = build_profile(conn, ["tblHole", "tblHole"], max_codes=10, source="test")
    t = prof["tables"]["tblHole"]
    assert t["primary_key"] == ["HoleID"] and t["columns"]["HoleID"]["required"]
    assert t["columns"]["Type"]["lookup"] == "libType.Code"
    assert prof["codes"] == {"libType.Code": ["DD", "RC"], "libDriller.Name": None}   # 50 > max_codes
    assert prof["source"] == "test" and prof["built"]
    assert all(s.lstrip().upper().startswith("SELECT") for s in conn.sql)


def test_build_profile_unknown_table():
    with pytest.raises(ValueError, match="tblNope"):
        build_profile(_FakeConnection(**CATALOG), ["tblHole", "tblNope"])
