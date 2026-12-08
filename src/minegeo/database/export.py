"""Export MineGeo tables (data contract columns) as database import files, then check them against the profile.

An export mapping (YAML) says how one MineGeo table becomes one database table::

    table: tblDHColl                  # database table
    columns:                          # database column: MineGeo column
      Hole_ID: hole_id
      NAT_East: x
    values:                           # optional: translate codes, per database column
      NAT_Grid_ID: {"EPSG:32633": WGS84_33N}
    expressions:                      # optional: pandas expressions on the MineGeo columns
      Interval_Length: to_m - from_m
    constants:                        # optional: the same value on every row (can be overridden per run)
      Data_Source: MineGeo export

Mappings that name a real database (its codes, its datasets) belong outside the public repository, next to the
private profile. The export never writes to the database: it writes a CSV and the same check as ``db-check``,
so only the ``_ready.csv`` rows are loaded with the database's own import tool.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import pandas as pd
import yaml

from minegeo.database.check import CheckResult, check_table


def load_mapping(path: str | Path) -> dict:
    """Read an export mapping (YAML).

    Raises:
        ValueError: the mapping has no ``table`` or no ``columns``.
    """
    with open(path, encoding="utf-8") as fh:
        m = yaml.safe_load(fh) or {}
    if not m.get("table") or not m.get("columns"):
        raise ValueError("an export mapping needs 'table' and 'columns'")
    return m


def export_table(df: pd.DataFrame, mapping: Mapping, *, constants: Mapping[str, object] | None = None,
                 profile: dict | None = None) -> tuple[pd.DataFrame, CheckResult | None]:
    """Turn a MineGeo table into database rows and (with a profile) check them.

    Args:
        df: MineGeo table (data contract column names).
        mapping: export mapping (see module notes).
        constants: values that override or add to the mapping's ``constants`` for this run.
        profile: database profile; when given the rows are checked like ``db-check``.

    Returns:
        ``(rows, check)``; ``check`` is None without a profile.

    Raises:
        KeyError: a mapped MineGeo column is missing from ``df``.
    """
    cols = mapping["columns"]
    missing = sorted({src for src in cols.values() if src not in df.columns})
    if missing:
        raise KeyError(f"the file has no column {', '.join(missing)} (needed by the export mapping)")
    out = pd.DataFrame(index=df.index)
    for db_col, src in cols.items():
        out[db_col] = df[src]
    for db_col, expr in (mapping.get("expressions") or {}).items():
        out[db_col] = df.eval(expr)
    for db_col, table in (mapping.get("values") or {}).items():
        if db_col in out.columns:
            out[db_col] = out[db_col].map(lambda v, t=table: t.get(v, v) if pd.notna(v) else v)
    for db_col, v in {**(mapping.get("constants") or {}), **dict(constants or {})}.items():
        out[db_col] = v
    out = out.reset_index(drop=True)
    if profile is None:
        return out, None
    text = out.astype(object).where(out.notna(), None)
    text = text.apply(lambda s: s.map(lambda v: v if v is None or isinstance(v, str) else
                                      (str(int(v)) if isinstance(v, float) and v.is_integer() else str(v))))
    return out, check_table(text, profile, mapping["table"])


def export_file(path: str | Path, mapping_path: str | Path, out_dir: str | Path, *,
                profile_path: str | Path | None = None, constants: Mapping[str, object] | None = None) -> dict:
    """Export a MineGeo CSV with a mapping; write ``<table>_export.csv`` and, with a profile, the check files.

    Returns:
        ``{"table", "rows", "export", "ready", "held", "issues"}`` (paths for the files written, counts as ints).
    """
    from minegeo.database.profile import load_profile

    mapping = load_mapping(mapping_path)
    df = pd.read_csv(path)
    prof = load_profile(profile_path) if profile_path else None
    rows, chk = export_table(df, mapping, constants=constants, profile=prof)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    t = mapping["table"]
    res = {"table": t, "rows": len(rows), "export": out / f"{t}_export.csv"}
    rows.to_csv(res["export"], index=False)
    if chk is not None:
        for k in ("ready", "held"):
            res[k] = out / f"{t}_{k}.csv"
            getattr(chk, k).to_csv(res[k], index=False)
        res["issues"] = out / f"{t}_issues.csv"
        chk.issues.to_csv(res["issues"], index=False)
        res["n_ready"], res["n_held"] = len(chk.ready), len(chk.held)
    return res
