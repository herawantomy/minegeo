"""Check an import file against a database profile and split it into ready and held rows.

File-level problems (unknown columns, a required column missing) hold every row. Row-level problems hold only that
row: a required value empty, text in a numeric or date column, text longer than the column, a code that is not in
the code list, or a primary key repeated inside the file. Codes are compared exactly; when a value only differs by
case or surrounding spaces the message says so, because databases often keep such codes as distinct values.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

NUMERIC_TYPES = {"int", "bigint", "smallint", "tinyint", "decimal", "numeric", "float", "real", "money",
                 "smallmoney"}
DATE_TYPES = {"date", "datetime", "datetime2", "smalldatetime", "datetimeoffset"}
BIT_VALUES = {"0", "1", "true", "false", "yes", "no"}
DEFAULT_DATE_FORMATS = ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%m/%d/%Y", "%m/%d/%Y %H:%M:%S")


@dataclass
class CheckResult:
    """Rows that can be imported, rows held back and the issues found (one row per problem)."""

    ready: pd.DataFrame
    held: pd.DataFrame
    issues: pd.DataFrame = field(default_factory=pd.DataFrame)

    def summary(self) -> pd.DataFrame:
        """Issue counts per check."""
        if self.issues.empty:
            return pd.DataFrame(columns=["check", "count"])
        return self.issues.groupby("check").size().rename("count").reset_index().sort_values("count",
                                                                                           ascending=False)


def _empty(v) -> bool:
    return v is None or (isinstance(v, float) and pd.isna(v)) or (isinstance(v, str) and v.strip() == "")


def _is_date(text: str, formats: Sequence[str]) -> bool:
    for f in formats:
        try:
            dt.datetime.strptime(text, f)
            return True
        except ValueError:
            continue
    return False


def _code_text(v) -> str:
    """Codes as text; whole numbers read as floats (``12.0``) compare as ``12``."""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def check_table(df: pd.DataFrame, profile: dict, table: str,
                date_formats: Sequence[str] = DEFAULT_DATE_FORMATS) -> CheckResult:
    """Check one table's rows against the profile.

    Args:
        df: rows to import, column names as in the database (read with ``dtype=str`` to keep codes exact).
        profile: profile from :func:`minegeo.database.build_profile` or :func:`load_profile`.
        table: database table the rows go to.
        date_formats: accepted date formats (``strptime`` codes).

    Returns:
        Ready rows, held rows and the issues; the row number in issues is the 1-based data row of the file.

    Raises:
        KeyError: the table is not in the profile.
    """
    if table not in profile["tables"]:
        raise KeyError(f"table {table!r} is not in the profile")
    spec = profile["tables"][table]
    cols = spec["columns"]
    codes = profile.get("codes", {})
    issues: list[dict] = []
    held_rows: set[int] = set()

    def add(check, message, row=None, column=None, value=None):
        issues.append({"row": row, "column": column, "value": value, "check": check, "message": message})
        if row is not None:
            held_rows.add(row)

    file_error = False
    for c in df.columns:
        if c not in cols:
            add("unknown_column", f"column {c!r} is not in {table}", column=c)
            file_error = True
        elif not cols[c]["supply"]:
            add("column_not_supplied", f"column {c!r} is filled by the database; leave it out", column=c)
            file_error = True
    for c, info in cols.items():
        if info["required"] and c not in df.columns:
            add("missing_required_column", f"required column {c!r} is missing", column=c)
            file_error = True

    lookups = {}
    for c in df.columns:
        key = cols.get(c, {}).get("lookup")
        if key:
            allowed = codes.get(key)
            lookups[c] = (key, None if allowed is None else set(allowed),
                          None if allowed is None else {a.strip().lower(): a for a in allowed})

    for i, rec in enumerate(df.to_dict("records"), start=1):
        for c, v in rec.items():
            info = cols.get(c)
            if info is None or not info["supply"]:
                continue
            if _empty(v):
                if info["required"]:
                    add("required_empty", f"{c} is required", i, c, v)
                continue
            text = _code_text(v).strip() if not isinstance(v, str) else v
            t = info["type"]
            if t in NUMERIC_TYPES and pd.isna(pd.to_numeric(text.strip(), errors="coerce")):
                add("not_numeric", f"{c} must be a number", i, c, v)
            elif t == "bit" and text.strip().lower() not in BIT_VALUES:
                add("not_bit", f"{c} must be 0 or 1", i, c, v)
            elif t in DATE_TYPES and not _is_date(text.strip(), date_formats):
                add("not_date", f"{c} is not a date in {', '.join(date_formats)}", i, c, v)
            if info.get("max_length") and len(text) > info["max_length"]:
                add("too_long", f"{c} is {len(text)} characters, the column holds {info['max_length']}", i, c, v)
            if c in lookups:
                key, allowed, folded = lookups[c]
                code = _code_text(v)
                if allowed is not None and code not in allowed:
                    near = folded.get(code.strip().lower())
                    hint = f"; did you mean {near!r} (case or spaces differ)?" if near is not None else ""
                    add("unknown_code", f"{c} value {code!r} is not in {key}{hint}", i, c, v)

    pk = [c for c in spec.get("primary_key", []) if c in df.columns]
    if pk and len(pk) == len(spec["primary_key"]):
        dup = df.duplicated(pk, keep=False).to_numpy()
        for i in (dup.nonzero()[0] + 1):
            add("duplicate_key", f"primary key {pk} repeats inside the file", int(i))
    unverified = sorted(c for c, (_, allowed, _) in lookups.items() if allowed is None)
    for c in unverified:
        add("lookup_not_verified", f"{c} refers to {lookups[c][0]}, too large to copy; not checked")

    mask = pd.Series(True, index=df.index) if file_error else \
        pd.Series([(i + 1) in held_rows for i in range(len(df))], index=df.index)
    found = pd.DataFrame(issues, columns=["row", "column", "value", "check", "message"])
    found["row"] = found["row"].astype("Int64")
    return CheckResult(df[~mask].copy(), df[mask].copy(), found)


def check_file(path: str | Path, profile: dict, table: str, out_dir: str | Path,
               date_formats: Sequence[str] = DEFAULT_DATE_FORMATS) -> dict[str, Path]:
    """Check a CSV or Excel file and write ``<name>_ready.csv``, ``_held.csv``, ``_issues.csv`` and ``_check.md``.

    Args:
        path: input file (``.csv``, ``.xlsx`` or ``.xls``), read as text so codes stay exact; from an Excel file
            the ``Data`` sheet is read if there is one (import templates), else the first sheet.
        profile: database profile.
        table: target table.
        out_dir: output folder (created if missing). The input file is not changed.

    Returns:
        Paths of the files written.
    """
    path, out = Path(path), Path(out_dir)
    if path.suffix.lower() in (".xlsx", ".xls"):
        sheets = pd.ExcelFile(path).sheet_names
        df = pd.read_excel(path, dtype=str, sheet_name="Data" if "Data" in sheets else 0)   # MineGeo templates
        df = df.dropna(how="all")
    else:
        df = pd.read_csv(path, dtype=str, keep_default_na=False, na_values=[""])
    res = check_table(df, profile, table, date_formats)
    out.mkdir(parents=True, exist_ok=True)
    stem = path.stem
    paths = {k: out / f"{stem}_{k}.csv" for k in ("ready", "held", "issues")}
    res.ready.to_csv(paths["ready"], index=False)
    res.held.to_csv(paths["held"], index=False)
    res.issues.to_csv(paths["issues"], index=False)
    lines = [f"# Import check: {path.name} -> {table}", "",
             f"- Rows in file: {len(df)}", f"- Ready to import: {len(res.ready)}", f"- Held: {len(res.held)}", ""]
    summ = res.summary()
    if not summ.empty:
        lines += ["| Check | Count |", "|---|---|"] + [f"| {r.check} | {r['count']} |" for _, r in summ.iterrows()]
    paths["check"] = out / f"{stem}_check.md"
    paths["check"].write_text("\n".join(lines) + "\n", encoding="utf-8")
    return paths
