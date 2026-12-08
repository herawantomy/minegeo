import datetime as dt

import numpy as np
import pandas as pd
import pytest
from openpyxl import load_workbook

from minegeo.cli import main
from minegeo.production import (
    TABLES,
    check_table,
    grade_column_name,
    grade_columns,
    metallurgical_balance,
    mill_stage,
    read_template,
    template_columns,
    write_template,
)
from minegeo.reconciliation import reconcile
from minegeo.stockpile import run_ledger


@pytest.mark.parametrize("table", sorted(TABLES))
def test_template_example_reads_clean(tmp_path, table):
    p = write_template(table, tmp_path / f"{table}.xlsx")
    chk = read_template(p, sheet="Example")
    assert chk.table == table
    assert len(chk.ready) == len(chk.data) > 0
    assert not (chk.issues.level == "error").any()
    empty = read_template(p)                       # the Data sheet starts empty
    assert empty.data.empty and not (empty.issues.level == "error").any()


def test_template_layout(tmp_path):
    p = write_template("mill_feed", tmp_path / "m.xlsx", elements=[("Au", "g/t"), ("Cu", "%")])
    wb = load_workbook(p)
    assert wb.sheetnames == ["Read me", "Data", "Example", "Lists"]
    header = [c.value for c in wb["Data"][1]]
    assert header == template_columns("mill_feed", [("Au", "g/t"), ("Cu", "%")])
    assert header.index("Cu_pct") < header.index("comment")
    assert wb["Data"].data_validations.dataValidation      # drop-downs and range checks exist


def test_grade_column_names():
    assert grade_column_name("Cu", "%") == "Cu_pct" and grade_column_name("Au", "g/t") == "Au_gpt"
    assert grade_columns(["Au_gpt", "Cu_pct", "tonnes_dry", "Au"]) == {"Au_gpt": "g/t", "Cu_pct": "%"}
    with pytest.raises(ValueError):
        grade_column_name("gold", "g/t")


def _movement(**kw):
    row = dict(date="05/01/2026", shift="Day", source_type="Bench", source_id="B1", destination_type="Crusher",
               destination_id="CR01", material_class="HG", tonnes_dry=100)
    row.update(kw)
    return row


def test_movement_errors_hold_rows():
    df = pd.DataFrame([_movement(), _movement(shift="day"), _movement(tonnes_dry=-5), _movement(date="31/02/2026"),
                       _movement(tonnes_dry=None, tonnes_wet=100), _movement(tonnes_dry=None)])
    chk = check_table(df, "movements", first_row=2)
    assert list(chk.ready.row) == [2]
    by_row = chk.issues.set_index("row").check
    assert by_row[3] == "unknown_code" and "case-sensitive" in chk.issues.message[chk.issues.row == 3].iloc[0]
    assert by_row[4] == "out_of_range" and by_row[5] == "bad_date"
    assert by_row[6] == "moisture_missing" and by_row[7] == "missing_tonnes"


def test_wet_tonnes_fill_dry_and_mismatch_warns():
    df = pd.DataFrame([_movement(tonnes_dry=None, tonnes_wet=200, moisture_pct=5),
                       _movement(tonnes_dry=150, tonnes_wet=200, moisture_pct=5)])
    chk = check_table(df, "movements")
    assert chk.ready.tonnes_dry.iloc[0] == pytest.approx(190)
    assert set(chk.issues.check) == {"dry_filled", "dry_wet_mismatch"} and len(chk.ready) == 2


def test_missing_required_column_holds_everything():
    df = pd.DataFrame([_movement()]).drop(columns="material_class")
    chk = check_table(df, "movements")
    assert chk.ready.empty and "missing_column" in set(chk.issues.check)


def test_site_codes_from_lists_sheet(tmp_path):
    p = write_template("movements", tmp_path / "mv.xlsx", example=False)
    wb = load_workbook(p)
    lists = wb["Lists"]
    col = [c.value for c in lists[1]].index("material_class") + 1
    lists.cell(lists.max_row + 1, col, "Transition")
    data = wb["Data"]
    for j, v in enumerate([dt.date(2026, 1, 5), "Day", "Bench", "B1", "Crusher", "CR01", "Transition"], 1):
        data.cell(2, j, v)
    data.cell(2, [c.value for c in data[1]].index("tonnes_dry") + 1, 50)
    wb.save(p)
    chk = read_template(p)
    assert len(chk.ready) == 1 and chk.ready.material_class.iloc[0] == "Transition"


def test_stockpile_ledger_weighted_grade_and_survey():
    df = pd.DataFrame([
        dict(date="01/01/2026", stockpile_id="SP1", movement="IN", tonnes_dry=100, Au_gpt=1.0),
        dict(date="02/01/2026", stockpile_id="SP1", movement="IN", tonnes_dry=100, Au_gpt=3.0),
        dict(date="03/01/2026", stockpile_id="SP1", movement="OUT", tonnes_dry=50),
        dict(date="04/01/2026", stockpile_id="SP1", movement="SURVEY", volume_m3=70, density_t_m3=2.0),
    ])
    chk = check_table(df, "stockpile")
    assert not (chk.issues.level == "error").any()
    led, issues = run_ledger(chk.ready)
    assert led.Au_gpt_balance.tolist() == pytest.approx([1.0, 2.0, 2.0, 2.0])
    assert led.Au_gpt_applied.iloc[2] == pytest.approx(2.0)            # reclaim carries the average grade
    assert led.balance_t.tolist() == pytest.approx([100, 200, 150, 140])
    assert led.survey_difference_t.iloc[3] == pytest.approx(-10)
    assert issues.check.tolist() == ["survey_difference"]             # -6.7 % is outside the 5 % limit


def test_stockpile_overdrawn_and_unknown_grade():
    df = pd.DataFrame([
        dict(date="01/01/2026", stockpile_id="SP1", movement="IN", tonnes_dry=100, Au_gpt=1.0),
        dict(date="02/01/2026", stockpile_id="SP1", movement="IN", tonnes_dry=100),
        dict(date="03/01/2026", stockpile_id="SP1", movement="OUT", tonnes_dry=250),
    ])
    chk = check_table(df, "stockpile")
    assert "no_grade_on_addition" in set(chk.issues.check)
    led, issues = run_ledger(chk.ready)
    assert np.isnan(led.Au_gpt_balance.iloc[1])                        # unknown, never diluted with zero
    assert issues.check.tolist() == ["overdrawn"] and led.balance_t.iloc[2] == pytest.approx(-50)


def test_metallurgical_balance_recovery(tmp_path):
    chk = read_template(write_template("met_balance", tmp_path / "mb.xlsx"), sheet="Example")
    table, issues = metallurgical_balance(chk.ready)
    cu = table[(table.element == "Cu") & (table["product"] == "Cu concentrate")].iloc[0]
    assert cu.metal == pytest.approx(875) and cu.recovery_pct == pytest.approx(875 / 1020 * 100)
    assert issues.empty
    tight, issues = metallurgical_balance(chk.ready, tolerance_pct=1.0)
    assert set(issues.check) == {"balance_out_of_tolerance"}


def test_met_balance_needs_one_feed_row():
    rows = [dict(period_start="01/01/2026", period_end="31/01/2026", stream="Tailings", tonnes_dry=10, Cu_pct=0.1)]
    chk = check_table(pd.DataFrame(rows), "met_balance")
    assert "feed_rows" in set(chk.issues.check) and chk.ready.empty


def test_mill_feed_feeds_reconciliation(tmp_path):
    chk = read_template(write_template("mill_feed", tmp_path / "mf.xlsx"), sheet="Example")
    mill = mill_stage(chk.ready)
    gc = pd.DataFrame({"period": ["2026-01"], "stage": ["gc_model"], "dry_t": [6000.0], "Cu_pct": [0.85]})
    res = reconcile(pd.concat([gc, mill]), {"Cu_pct": "%"}, {"F2": ("mill", "gc_model")})
    row = res[res.period == "2026-01"].iloc[0]
    assert row.tonnage_factor == pytest.approx(mill.dry_t.sum() / 6000)


def test_cli_template_and_check(tmp_path, capsys):
    assert main(["template", "all", "--out", str(tmp_path)]) == 0
    f = tmp_path / "minegeo_stockpile_template.xlsx"
    assert main(["prod-check", str(f), "--sheet", "Example", "--out", str(tmp_path / "chk")]) == 0
    assert (tmp_path / "chk" / "stockpile_ledger.csv").exists()
    assert "ready: 4" in capsys.readouterr().out


def test_a_checked_table_can_be_checked_again(tmp_path):
    chk = read_template(write_template("met_balance", tmp_path / "mb.xlsx"), sheet="Example")
    again = check_table(chk.ready, "met_balance")
    assert again.held.empty and len(again.ready) == len(chk.ready)
    assert again.ready["row"].tolist() == list(range(1, len(chk.ready) + 1))
