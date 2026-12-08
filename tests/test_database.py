import pandas as pd
import pytest

from minegeo.database import (
    check_file,
    check_table,
    load_profile,
    profile_from_catalog,
    save_profile,
    template_columns,
    write_import_template,
)

COLUMNS = [
    ("tblSample", "SampleID", 1, "varchar", 20, None, None, "NO", None, 0, 0),
    ("tblSample", "HoleID", 2, "varchar", 20, None, None, "NO", None, 0, 0),
    ("tblSample", "From_m", 3, "float", None, 53, None, "NO", None, 0, 0),
    ("tblSample", "SampleType", 4, "varchar", 10, None, None, "YES", None, 0, 0),
    ("tblSample", "Sampled", 5, "datetime", None, None, None, "YES", None, 0, 0),
    ("tblSample", "Superseded", 6, "bit", None, None, None, "NO", "((0))", 0, 0),
    ("tblSample", "RowID", 7, "int", None, 10, 0, "NO", None, 1, 0),
    ("tblSample", "ts", 8, "timestamp", None, None, None, "NO", None, 0, 0),
]
PKS = [("tblSample", "SampleID")]
FKS = [("tblSample", "SampleType", "tblLibType", "Code"), ("tblSample", "HoleID", "tblCollar", "HoleID")]
CODES = {"tblLibType.Code": ["RC", "CORE", "DUP"], "tblCollar.HoleID": None}


@pytest.fixture
def profile():
    return profile_from_catalog(COLUMNS, PKS, FKS, CODES)


def test_profile_flags(profile):
    cols = profile["tables"]["tblSample"]["columns"]
    assert cols["SampleID"]["required"] and not cols["SampleType"]["required"]
    assert not cols["Superseded"]["required"]            # has a default
    assert not cols["RowID"]["supply"] and not cols["ts"]["supply"]
    assert cols["SampleType"]["lookup"] == "tblLibType.Code"
    assert profile["tables"]["tblSample"]["primary_key"] == ["SampleID"]


def test_good_rows_are_ready(profile):
    df = pd.DataFrame({"SampleID": ["S1", "S2"], "HoleID": ["H1", "H1"], "From_m": ["0", "1.5"],
                       "SampleType": ["RC", "DUP"], "Sampled": ["11/30/2026", "2026-12-01"]})
    r = check_table(df, profile, "tblSample")
    assert len(r.ready) == 2 and r.held.empty
    assert set(r.issues.check) == {"lookup_not_verified"}


def test_row_problems_are_held(profile):
    df = pd.DataFrame({"SampleID": ["S1", "S1", "S3", "S4", "S5", ""],
                       "HoleID": ["H1"] * 6,
                       "From_m": ["0", "1", "x", "3", "4", "5"],
                       "SampleType": ["RC", "RC", "RC", "rc ", "CHIP", "RC"],
                       "Sampled": ["", "", "", "", "31/12/2026", ""]})
    r = check_table(df, profile, "tblSample")
    checks = set(r.issues.check)
    assert {"duplicate_key", "not_numeric", "unknown_code", "not_date", "required_empty"} <= checks
    assert len(r.ready) == 0 and len(r.held) == 6
    hint = r.issues[(r.issues.check == "unknown_code") & (r.issues.row == 4)].message.iloc[0]
    assert "did you mean 'RC'" in hint


def test_file_level_problems_hold_everything(profile):
    df = pd.DataFrame({"SampleID": ["S1"], "From_m": ["0"], "Extra": ["?"], "RowID": ["5"]})
    r = check_table(df, profile, "tblSample")
    assert {"unknown_column", "missing_required_column", "column_not_supplied"} <= set(r.issues.check)
    assert r.ready.empty and len(r.held) == 1


def test_too_long(profile):
    df = pd.DataFrame({"SampleID": ["X" * 25], "HoleID": ["H1"], "From_m": ["0"]})
    r = check_table(df, profile, "tblSample")
    assert "too_long" in set(r.issues.check)


def test_check_file_round_trip(profile, tmp_path):
    p = save_profile(profile, tmp_path / "p.profile.yaml")
    prof = load_profile(p)
    src = tmp_path / "samples.csv"
    pd.DataFrame({"SampleID": ["S1", "S2"], "HoleID": ["H1", "H1"], "From_m": ["0", "y"]}).to_csv(src, index=False)
    before = src.read_bytes()
    out = check_file(src, prof, "tblSample", tmp_path / "out")
    assert src.read_bytes() == before
    assert len(pd.read_csv(out["ready"])) == 1 and len(pd.read_csv(out["held"])) == 1
    assert "Ready to import: 1" in out["check"].read_text(encoding="utf-8")


def test_import_template_round_trip(profile, tmp_path):
    from openpyxl import load_workbook

    assert template_columns(profile, "tblSample") == ["SampleID", "HoleID", "From_m", "SampleType", "Sampled",
                                                      "Superseded"]                  # RowID and ts are not supplied
    p = write_import_template(profile, "tblSample", tmp_path / "t.xlsx", exclude=["Superseded"],
                              notes={"SampleType": "RC or CORE"},
                              example_rows=[{"SampleID": "S1", "HoleID": "H1", "From_m": 0, "SampleType": "RC"}])
    wb = load_workbook(p)
    assert wb.sheetnames == ["Read me", "Data", "Example", "Lists"]
    assert [c.value for c in wb["Data"][1]] == ["SampleID", "HoleID", "From_m", "SampleType", "Sampled"]
    assert [c.value for c in wb["Lists"]["A"]] == ["tblLibType.Code", "CORE", "DUP", "RC"]
    data = wb["Data"]
    for j, v in enumerate(["S9", "H1", 1.5, "DUP"], 1):
        data.cell(2, j, v)
    data.cell(3, 1, "S10")                                   # HoleID missing -> held
    wb.save(p)
    paths = check_file(p, profile, "tblSample", tmp_path / "out")
    ready = pd.read_csv(paths["ready"])
    assert ready.SampleID.tolist() == ["S9"]
    assert "required_empty" in set(pd.read_csv(paths["issues"]).check)


def test_export_table_maps_values_and_checks(profile, tmp_path):
    from minegeo.database import export_file, export_table

    df = pd.DataFrame({"sample_id": ["S1", "S2"], "hole_id": ["H1", "H1"], "from_m": [0.0, 1.0],
                       "kind": ["rc", "dd"]})
    mapping = {"table": "tblSample",
               "columns": {"SampleID": "sample_id", "HoleID": "hole_id", "From_m": "from_m", "SampleType": "kind"},
               "values": {"SampleType": {"rc": "RC", "dd": "CORE"}}, "constants": {"Superseded": 0}}
    rows, chk = export_table(df, mapping, profile=profile)
    assert rows.SampleType.tolist() == ["RC", "CORE"] and rows.Superseded.tolist() == [0, 0]
    assert len(chk.ready) == 2
    rows2, chk2 = export_table(df, mapping, constants={"SampleType": "XX"}, profile=profile)
    assert len(chk2.held) == 2 and "unknown_code" in set(chk2.issues.check)
    with pytest.raises(KeyError):
        export_table(df.drop(columns="kind"), mapping)
    import yaml
    (tmp_path / "m.yaml").write_text(yaml.safe_dump(mapping), encoding="utf-8")
    save_profile(profile, tmp_path / "p.yaml")
    df.to_csv(tmp_path / "s.csv", index=False)
    res = export_file(tmp_path / "s.csv", tmp_path / "m.yaml", tmp_path / "out", profile_path=tmp_path / "p.yaml")
    assert res["n_ready"] == 2 and res["export"].exists()
