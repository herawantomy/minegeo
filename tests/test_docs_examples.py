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
