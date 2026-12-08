"""Import profile of a SQL Server drillhole database, read from its own catalog.

A profile lists, for each table to be loaded, its columns (type, length, required or not), its primary key and,
for every column with a foreign key, the code table and the allowed codes. It is built with ``SELECT`` statements
only, so it can be pointed at a live database. The result is a plain dictionary saved as YAML.

Code lists of large parent tables (more than ``max_codes`` rows, e.g. a collar table referenced by a sample table)
are not copied; the profile records the reference only and the checker reports those values as not verified.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Sequence
from pathlib import Path

import yaml

NO_VALUE_TYPES = {"timestamp", "rowversion"}

_COLUMNS_SQL = """
SELECT c.TABLE_NAME, c.COLUMN_NAME, c.ORDINAL_POSITION, c.DATA_TYPE, c.CHARACTER_MAXIMUM_LENGTH,
       c.NUMERIC_PRECISION, c.NUMERIC_SCALE, c.IS_NULLABLE, c.COLUMN_DEFAULT,
       COLUMNPROPERTY(OBJECT_ID(QUOTENAME(c.TABLE_SCHEMA) + '.' + QUOTENAME(c.TABLE_NAME)),
                      c.COLUMN_NAME, 'IsIdentity'),
       COLUMNPROPERTY(OBJECT_ID(QUOTENAME(c.TABLE_SCHEMA) + '.' + QUOTENAME(c.TABLE_NAME)),
                      c.COLUMN_NAME, 'IsComputed')
FROM INFORMATION_SCHEMA.COLUMNS c WHERE c.TABLE_NAME IN ({marks}) ORDER BY c.TABLE_NAME, c.ORDINAL_POSITION"""

_PK_SQL = """
SELECT tc.TABLE_NAME, kcu.COLUMN_NAME
FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS tc
JOIN INFORMATION_SCHEMA.KEY_COLUMN_USAGE kcu
  ON tc.CONSTRAINT_NAME = kcu.CONSTRAINT_NAME AND tc.TABLE_SCHEMA = kcu.TABLE_SCHEMA
WHERE tc.CONSTRAINT_TYPE = 'PRIMARY KEY' AND tc.TABLE_NAME IN ({marks}) ORDER BY tc.TABLE_NAME, kcu.ORDINAL_POSITION"""

_FK_SQL = """
SELECT OBJECT_NAME(fk.parent_object_id), cp.name, OBJECT_NAME(fk.referenced_object_id), cr.name
FROM sys.foreign_keys fk
JOIN sys.foreign_key_columns fkc ON fk.object_id = fkc.constraint_object_id
JOIN sys.columns cp ON cp.object_id = fkc.parent_object_id AND cp.column_id = fkc.parent_column_id
JOIN sys.columns cr ON cr.object_id = fkc.referenced_object_id AND cr.column_id = fkc.referenced_column_id
WHERE OBJECT_NAME(fk.parent_object_id) IN ({marks})"""


def _quote(name: str) -> str:
    """SQL Server bracket quoting for a catalog name."""
    return "[" + str(name).replace("]", "]]") + "]"


def profile_from_catalog(columns: Iterable[Sequence], primary_keys: Iterable[Sequence],
                         foreign_keys: Iterable[Sequence], codes: dict[str, list | None]) -> dict:
    """Assemble a profile from catalog rows (pure function, no database needed).

    Args:
        columns: rows of ``table, column, position, type, max_length, precision, scale, is_nullable ("YES"/"NO"),
            default, is_identity (0/1), is_computed (0/1)``.
        primary_keys: rows of ``table, column`` in key order.
        foreign_keys: rows of ``table, column, referenced_table, referenced_column``.
        codes: ``{"refTable.refColumn": [codes] or None}``; ``None`` means the list was too long to copy.

    Returns:
        ``{"tables": {table: {"primary_key": [...], "columns": {...}}}, "codes": {...}}``.
    """
    tables: dict[str, dict] = {}
    for table, col, pos, dtype, max_len, prec, scale, nullable, default, ident, comp in columns:
        t = tables.setdefault(table, {"primary_key": [], "columns": {}})
        dtype = str(dtype).lower()
        info = {
            "position": int(pos), "type": dtype,
            "max_length": int(max_len) if max_len not in (None, -1) else None,
            "precision": int(prec) if prec is not None else None,
            "scale": int(scale) if scale is not None else None,
            "nullable": str(nullable).upper() == "YES",
            "has_default": default is not None,
            "identity": bool(ident), "computed": bool(comp),
        }
        info["supply"] = not (info["identity"] or info["computed"] or dtype in NO_VALUE_TYPES)
        info["required"] = info["supply"] and not info["nullable"] and not info["has_default"]
        t["columns"][col] = info
    for table, col in primary_keys:
        if table in tables:
            tables[table]["primary_key"].append(col)
    for table, col, ref_table, ref_col in foreign_keys:
        if table in tables and col in tables[table]["columns"]:
            tables[table]["columns"][col]["lookup"] = f"{ref_table}.{ref_col}"
    return {"tables": tables, "codes": {k: (sorted(map(str, v)) if v is not None else None)
                                         for k, v in codes.items()}}


def build_profile(connection, tables: Sequence[str], max_codes: int = 5000, source: str = "") -> dict:
    """Read the catalog of a SQL Server database (``SELECT`` only) and return its import profile.

    Args:
        connection: an open DB-API connection (e.g. ``pyodbc.connect(..., readonly=True)``).
        tables: table names to profile.
        max_codes: largest code table copied into the profile.
        source: free text describing the database, stored in the profile.

    Returns:
        The profile dictionary (see :func:`profile_from_catalog`) with a ``built`` date and ``source``.

    Raises:
        ValueError: a requested table does not exist.
    """
    tables = list(dict.fromkeys(tables))
    marks = ",".join("?" * len(tables))
    cur = connection.cursor()
    columns = cur.execute(_COLUMNS_SQL.format(marks=marks), tables).fetchall()
    missing = sorted(set(tables) - {r[0] for r in columns})
    if missing:
        raise ValueError(f"tables not found: {', '.join(missing)}")
    pks = cur.execute(_PK_SQL.format(marks=marks), tables).fetchall()
    fks = cur.execute(_FK_SQL.format(marks=marks), tables).fetchall()
    codes: dict[str, list | None] = {}
    for _, _, ref_table, ref_col in fks:
        key = f"{ref_table}.{ref_col}"
        if key in codes:
            continue
        n = cur.execute(f"SELECT COUNT(*) FROM {_quote(ref_table)}").fetchone()[0]
        if n > max_codes:
            codes[key] = None
            continue
        rows = cur.execute(f"SELECT DISTINCT {_quote(ref_col)} FROM {_quote(ref_table)} "
                           f"WHERE {_quote(ref_col)} IS NOT NULL").fetchall()
        codes[key] = [r[0] for r in rows]
    prof = profile_from_catalog(columns, pks, fks, codes)
    prof["built"] = dt.date.today().isoformat()
    prof["source"] = source
    return prof


def save_profile(profile: dict, path: str | Path) -> Path:
    """Write a profile as YAML (UTF-8)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        yaml.safe_dump(profile, fh, sort_keys=False, allow_unicode=True)
    return path


def load_profile(path: str | Path) -> dict:
    """Read a profile written by :func:`save_profile`."""
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)
