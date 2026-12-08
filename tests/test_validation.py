"""The independent validation cases (validation/run_validation.py) pass, and docs/VALIDATION.md is current."""

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "validation" / "run_validation.py"


def _load():
    spec = importlib.util.spec_from_file_location("run_validation", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_every_validation_case_passes_and_the_report_is_current():
    mod = _load()
    res = mod.run_all()
    assert len(res) >= 20
    assert (res["result"] == "pass").all(), res[res["result"] != "pass"].to_string()
    assert mod.DOC.read_text(encoding="utf-8") == mod.markdown(res), \
        "docs/VALIDATION.md is out of date: run python validation/run_validation.py"
