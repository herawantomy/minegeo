"""Every ```python block in docs/ and README.md runs as written, so worked examples cannot go stale."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DOCS = sorted((ROOT / "docs").glob("*.md")) + [ROOT / "README.md"]
BLOCKS = [(p.name, i, code) for p in DOCS
          for i, code in enumerate(re.findall(r"```python\n(.*?)```", p.read_text(encoding="utf-8"), re.S))]


def test_there_are_examples():
    assert any(name == "reconciliation.md" for name, _, _ in BLOCKS)


@pytest.mark.parametrize("name,i,code", BLOCKS, ids=[f"{n}#{i}" for n, i, _ in BLOCKS])
def test_doc_example_runs(name, i, code, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    exec(compile(code, f"{name}#{i}", "exec"), {"__name__": "__doc_example__"})


def test_readme_states_the_current_version_and_test_count(request):
    import minegeo

    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert f"Version: **{minegeo.__version__}**" in readme, "update the version line in README.md"
    collected = len(request.session.items)
    if collected < 200:                                    # only part of the suite is running: count unknown
        pytest.skip("test count is checked when the whole suite runs")
    claimed = int(re.search(r"More than (\d+) tests", readme).group(1))
    assert claimed <= collected, f"README claims more than {claimed} tests, the suite has {collected}"
