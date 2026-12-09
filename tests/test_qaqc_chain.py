import numpy as np
import pandas as pd
import pytest

from minegeo.blockmodel import make_grid
from minegeo.qaqc import run_qaqc
from minegeo.reconciliation import reconcile_period
from minegeo.toolkit import demo_qaqc

CERT = pd.DataFrame([{"standard_id": "A", "grade": "Au_gpt", "certified": 1.0, "sd": 0.05}])


def _row(sid, batch, t, au, std="", parent=""):
    return {"sample_id": sid, "batch": batch, "sample_type": t, "standard_id": std, "parent_id": parent, "Au_gpt": au}


def test_crm_rules_blanks_duplicates_and_batch_status():
    rows = [_row("S1", "B1", "RC", 2.0), _row("S2", "B1", "FDUP", 2.2, parent="S1"),
            _row("C1", "B1", "CRM", 1.05, "A"),                                 # z = 1 pass
            _row("C2", "B2", "CRM", 1.12, "A"), _row("C3", "B2", "CRM", 1.11, "A"),   # both > 2 SD high -> fail
            _row("C4", "B3", "CRM", 1.13, "A"),                                 # z = 2.6 warning
            _row("K1", "B3", "BLK", 0.2), _row("S3", "B3", "RC", 0.01), _row("S4", "B3", "FDUP", 0.03, parent="S3"),
            _row("C5", "B4", "CRM", np.nan, "A")]
    res = run_qaqc(pd.DataFrame(rows), CERT, blank_limits={"Au_gpt": 0.05}, min_mean={"Au_gpt": 0.05})
    st = res.crm.set_index("sample_id")["status"]
    assert st["C1"] == "pass" and st["C2"] == "fail" and st["C3"] == "fail" and st["C4"] == "warning"
    assert st["C5"] == "warning"                                                 # missing result is not zero
    b = res.batches.set_index("batch")["status"]
    assert b["B1"] == "pass" and b["B2"] == "fail" and b["B3"] == "fail" and b["B4"] == "warning"
    d = res.duplicates.set_index("sample_id")
    assert d.loc["S2", "hard_pct"] == pytest.approx(0.2 / 4.2 * 100) and d.loc["S2", "status"] == "pass"
    assert d.loc["S4", "status"] == "not judged"
    with pytest.raises(KeyError):
        run_qaqc(pd.DataFrame(rows).drop(columns="batch"))


def test_demo_qaqc_has_the_planted_faults():
    d = demo_qaqc()
    res = run_qaqc(d["assays"], d["certificates"], blank_limits={"Au_gpt": 0.05})
    b = res.batches.set_index("batch")
    assert b.loc["WO-002", "crm_fail"] >= 1
    assert b.loc["WO-003", "blank_fail"] == 1
    assert b.loc["WO-001", "status"] == "pass"


def test_reconcile_period_f1_f2_f3():
    def bm(au):
        g = make_grid((0.0, 0.0, 90.0), (10.0, 10.0, 10.0), (2, 2, 2)).assign(density=2.5)
        return g.assign(Au_gpt=au)
    flat = lambda z: pd.DataFrame({"x": np.repeat([-10.0, 30.0], 2), "y": np.tile([-10.0, 30.0], 2), "z": z})  # noqa
    res_bm = bm(2.0)
    gc_bm = bm(np.where(make_grid((0.0, 0.0, 90.0), (10.0, 10.0, 10.0), (2, 2, 2)).ix == 0, 3.0, 0.5))
    mill = pd.DataFrame({"period": ["x"], "stage": ["mill"], "dry_t": [5000.0], "Au_gpt": [2.7]})
    stages, f, falls = reconcile_period(res_bm, gc_bm, flat(110.0), flat(100.0), "P1", "Au_gpt >= 1", mill=mill)
    t = stages.groupby("stage")["dry_t"].sum()
    assert t["resource_model"] == pytest.approx(4 * 2500) and t["gc_model"] == pytest.approx(2 * 2500)
    f = f.set_index("factor")
    assert f.loc["F1", "tonnage_factor"] == pytest.approx(0.5) and f.loc["F1", "grade_factor"] == pytest.approx(1.5)
    assert f.loc["F3", "metal_factor"] == pytest.approx(f.loc["F1", "metal_factor"] * f.loc["F2", "metal_factor"])
    assert list(falls) == ["Au_gpt"]
    with pytest.raises(ValueError):
        reconcile_period(res_bm, gc_bm, flat(110.0), flat(100.0), "P1", "nonsense >>")


def test_samples_without_a_batch_are_grouped_not_crashing():
    rows = [_row("S1", "B1", "RC", 2.0), _row("C1", None, "CRM", 1.05, "A"), _row("S2", None, "RC", 1.0)]
    res = run_qaqc(pd.DataFrame(rows), CERT)
    b = res.batches.set_index("batch")
    assert set(b.index) == {"B1", "(no batch)"} and b.loc["(no batch)", "samples"] == 2
