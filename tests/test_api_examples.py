"""Every Stable function named in docs/API.md is called, not only imported, in a runnable example in
docs/EXAMPLES.md (CI runs those examples in tests/test_docs_examples.py)."""

import ast
import re
from pathlib import Path

DOCS = Path(__file__).resolve().parents[1] / "docs"


def _stable_names() -> set[str]:
    api = (DOCS / "API.md").read_text(encoding="utf-8")
    row = next(line for line in api.splitlines() if line.startswith("| **Stable** |"))
    names = set(re.findall(r"`([a-z_][a-z0-9_]*)`", row.split("|")[3]))
    return {n for n in names if "." not in n} - {"core", "blockmodel", "reconciliation", "qaqc", "database",
                                                  "production"}


def _called_names() -> set[str]:
    """Names of every function actually called in the example blocks, read from the syntax tree."""
    called: set[str] = set()
    for block in re.findall(r"```python\n(.*?)```", (DOCS / "EXAMPLES.md").read_text(encoding="utf-8"), re.S):
        for node in ast.walk(ast.parse(block)):
            if isinstance(node, ast.Call):
                f = node.func
                called.add(f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", ""))
    return called


def test_every_stable_function_is_called_in_an_example():
    names = _stable_names()
    assert len(names) > 25
    missing = sorted(names - _called_names())
    assert not missing, f"no example in docs/EXAMPLES.md calls: {missing}"
