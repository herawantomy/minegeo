"""Read MineGeo tables straight from a database: DuckDB, SQLite, Microsoft Access or any ODBC database.

A *source file* (YAML) says which database to open and how its tables become the MineGeo collar, survey and
interval tables::

    name: Mine database (copy)          # shown in the app
    database:
      kind: duckdb                       # duckdb | sqlite | access | odbc
      path: data/mine_copy.duckdb        # duckdb, sqlite, access: the file (relative to this source file)
      # connection: "DRIVER={ODBC Driver 17 for SQL Server};SERVER=MYSERVER;DATABASE=MYDB;Trusted_Connection=yes"
    params:                              # values used as :name in the queries; can be changed per run
      dataset: PRJ1
    tables:
      collar:
        from: holes                      # a table (with schema if needed, e.g. dbo.holes) ...
        where: dataset = :dataset        # ... optional filter
        columns:                         # MineGeo column: database column
          hole_id: HoleID
          x: East
          y: North
          z: RL
          depth: MaxDepth
        constants:                       # the same value on every row
          crs: "EPSG:32633"
      survey:
        from: surveys
        columns: {hole_id: HoleID, depth: Depth, azimuth: Azimuth, dip: Dip}
      interval:                          # or a full SELECT, e.g. to join samples and assays
        query: >
          SELECT s.HoleID, s.DepthFrom, s.DepthTo, s.SampleID, a.Au
          FROM samples s JOIN assays a ON a.SampleID = s.SampleID
          WHERE s.dataset = :dataset
        columns: {hole_id: HoleID, from_m: DepthFrom, to_m: DepthTo, sample_id: SampleID, Au_ppm: Au}

MineGeo only reads: every connection is opened read-only, and a query must be one ``SELECT`` (or ``WITH ...
SELECT``) statement. Columns that are not named in ``columns`` are kept with their database names. Every table
that is read is checked against the data contract (:func:`minegeo.core.contract.validate`), and the problems come
back as rows of an issues table.

DuckDB needs ``pip install minegeo[duckdb]``; Access and ODBC need ``pip install minegeo[db]`` (pyodbc) and the
matching ODBC driver (for Access: "Microsoft Access Driver (*.mdb, *.accdb)", 64-bit with 64-bit Python). Keep
passwords out of source files: use Windows authentication (``Trusted_Connection=yes``) where you can.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
import yaml

from minegeo.core.contract import validate

KINDS = ("duckdb", "sqlite", "access", "odbc")
TABLES = ("collar", "survey", "interval")       # checked against the data contract; other tables are read as they are
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
ACCESS_DRIVER = "Microsoft Access Driver (*.mdb, *.accdb)"
_WRITE_WORDS = ("insert", "update", "delete", "merge", "drop", "alter", "create", "truncate", "grant", "revoke",
                "exec", "execute", "call", "attach", "detach", "copy", "install", "load", "pragma", "vacuum",
                "checkpoint", "into")
_PARAM = re.compile(r"(?<![:\w]):([A-Za-z_]\w*)")


@dataclass
class Source:
    """A database source read from a source file (or built in code)."""

    kind: str
    target: str                                   # file path, or the ODBC connection string
    tables: dict[str, dict]
    params: dict[str, object] = field(default_factory=dict)
    name: str = ""
    results: str = ""                             # a DuckDB file for the app's run results ("" = none)

    def describe(self) -> str:
        """Kind and file name, never the connection string (it may hold a server name or a password)."""
        what = Path(self.target).name if self.kind != "odbc" else "ODBC connection"
        return f"{self.name} ({self.kind})" if self.name else f"{what} ({self.kind})"


def load_source(path: str | Path) -> Source:
    """Read and check a source file (YAML).

    Raises:
        ValueError: unknown ``kind``, no database file or connection, no tables, a table name that is not a plain
            name, or a table with neither ``from`` nor ``query``.
    """
    path = Path(path)
    with open(path, encoding="utf-8") as fh:
        spec = yaml.safe_load(fh) or {}
    return source_from_dict(spec, base=path.parent)


def source_from_dict(spec: Mapping, base: str | Path | None = None) -> Source:
    """Build a :class:`Source` from the parsed content of a source file; relative paths are read from ``base``."""
    db = dict(spec.get("database") or {})
    kind = str(db.get("kind", "")).lower()
    if kind not in KINDS:
        raise ValueError(f"database kind must be one of {', '.join(KINDS)} (got '{db.get('kind', '')}')")
    if kind == "odbc":
        target = str(db.get("connection") or "")
        if not target:
            raise ValueError("an odbc source needs database.connection (an ODBC connection string)")
    else:
        if not db.get("path"):
            raise ValueError(f"a {kind} source needs database.path (the database file)")
        p = Path(str(db["path"]))
        if not p.is_absolute() and base is not None:
            p = Path(base) / p
        target = str(p)
    tables = dict(spec.get("tables") or {})
    if not tables:
        raise ValueError("the source file has no tables (collar, survey, interval)")
    for t, ts in tables.items():
        if not _NAME.match(str(t)):
            raise ValueError(f"table name '{t}' must be letters, digits and _ (e.g. collar, survey, interval, blocks)")
        if not isinstance(ts, Mapping) or not (ts.get("from") or ts.get("query")):
            raise ValueError(f"table '{t}' needs 'from' (a database table) or 'query' (a SELECT)")
    results = str(spec.get("results") or "").strip()
    if results:
        if results.lower() == "same":
            if kind != "duckdb":
                raise ValueError("results: same needs a duckdb database; give the path of a results .duckdb file")
            results = target
        else:
            rp = Path(results)
            if not rp.is_absolute() and base is not None:
                rp = Path(base) / rp
            if rp.suffix.lower() != ".duckdb":
                raise ValueError("results must be a .duckdb file (MineGeo never writes into the source database)")
            results = str(rp)
    return Source(kind=kind, target=target, tables={k: dict(v) for k, v in tables.items()},
                  params=dict(spec.get("params") or {}), name=str(spec.get("name") or ""), results=results)


def check_select(sql: str) -> str:
    """Return ``sql`` if it is one read-only ``SELECT`` / ``WITH ... SELECT`` statement, else raise ValueError."""
    body = re.sub(r"--[^\n]*|/\*.*?\*/", " ", sql, flags=re.S)
    bare = re.sub(r"'(?:[^']|'')*'", "''", body)                       # text in quotes cannot trigger a refusal
    bare = re.sub(r'"(?:[^"]|"")*"|\[[^\]]*\]', "x", bare)              # nor can quoted names
    stmt = bare.strip().rstrip(";").strip()
    if ";" in stmt:
        raise ValueError("a source query must be a single statement (no ';' inside)")
    words = re.findall(r"[A-Za-z_]+", stmt.lower())
    if not words or words[0] not in ("select", "with"):
        raise ValueError("a source query must start with SELECT or WITH: MineGeo only reads from databases")
    bad = sorted(set(words) & set(_WRITE_WORDS))
    if bad:
        raise ValueError(f"a source query may only read; it contains: {', '.join(bad).upper()}")
    return body.strip().rstrip(";").strip()


def _quote(kind: str, name: str) -> str:
    if kind in ("access", "odbc"):
        return "[" + name.replace("]", "]]") + "]"
    return '"' + name.replace('"', '""') + '"'


def build_query(source: Source, table: str) -> str:
    """The SELECT that reads ``table`` (``query`` as given, or one built from ``from`` / ``columns`` / ``where``)."""
    ts = source.tables[table]
    if ts.get("query"):
        return check_select(str(ts["query"]))
    cols = dict(ts.get("columns") or {})
    sel = ", ".join(_quote(source.kind, str(c)) for c in dict.fromkeys(cols.values())) if cols else "*"
    sql = f"SELECT {sel} FROM {ts['from']}"
    if ts.get("where"):
        sql += f" WHERE {ts['where']}"
    return check_select(sql)


def bind_params(sql: str, params: Mapping[str, object]) -> tuple[str, list]:
    """Turn ``:name`` placeholders into ``?`` and return the values in order; text in quotes is left alone."""
    out, values, pos = [], [], 0
    for m in re.finditer(r"'(?:[^']|'')*'|" + _PARAM.pattern, sql):
        if m.group(0).startswith("'"):
            continue
        name = m.group(1)
        if name not in params:
            raise ValueError(f"the query uses :{name}, but no value is given for it (add it under params)")
        out.append(sql[pos:m.start()] + "?")
        values.append(params[name])
        pos = m.end()
    out.append(sql[pos:])
    return "".join(out), values


class _Connection:
    """One read-only connection; ``query`` returns a DataFrame."""

    def __init__(self, source: Source):
        self.kind = source.kind
        if source.kind == "duckdb":
            try:
                import duckdb
            except ImportError as exc:
                raise ValueError("reading DuckDB needs the duckdb package: pip install minegeo[duckdb]") from exc
            if not Path(source.target).exists():
                raise ValueError(f"database file not found: {source.target}")
            self.con = duckdb.connect(source.target, read_only=True)
        elif source.kind == "sqlite":
            if not Path(source.target).exists():
                raise ValueError(f"database file not found: {source.target}")
            self.con = sqlite3.connect(Path(source.target).resolve().as_uri() + "?mode=ro", uri=True)
        else:
            try:
                import pyodbc
            except ImportError as exc:
                raise ValueError(f"reading {source.kind} needs the pyodbc package: pip install minegeo[db]") from exc
            if source.kind == "access":
                if not Path(source.target).exists():
                    raise ValueError(f"database file not found: {source.target}")
                conn_str = f"DRIVER={{{ACCESS_DRIVER}}};DBQ={Path(source.target).resolve()};ReadOnly=1"
            else:
                conn_str = source.target
            self.con = pyodbc.connect(conn_str, readonly=True, autocommit=True)

    def query(self, sql: str, values: list) -> pd.DataFrame:
        if self.kind == "duckdb":
            return self.con.execute(sql, values).fetchdf()
        cur = self.con.cursor()
        cur.execute(sql, values)
        cols = [d[0] for d in cur.description]
        return pd.DataFrame.from_records([tuple(r) for r in cur.fetchall()], columns=cols)

    def close(self) -> None:
        self.con.close()


def read_source(source: Source | str | Path, tables: list[str] | tuple[str, ...] | None = None,
                params: Mapping[str, object] | None = None) -> tuple[dict[str, pd.DataFrame], pd.DataFrame]:
    """Read MineGeo tables from a database.

    Args:
        source: a :class:`Source` or the path of a source file.
        tables: which tables to read (default: every table in the source); ``collar``, ``survey`` and
            ``interval`` are checked against the data contract, other tables are read as they are.
        params: values for the ``:name`` placeholders, over the source file's own ``params``.

    Returns:
        ``(tables, issues)``: one DataFrame per table with MineGeo column names (database columns that are not
        mapped keep their names), and the contract check of every table with a ``table`` column.

    Raises:
        ValueError: the database cannot be opened, a query is not a single SELECT, a placeholder has no value, or
            a mapped database column is missing from the result.
    """
    src = load_source(source) if isinstance(source, (str, Path)) else source
    wanted = list(tables or src.tables)
    unknown = [t for t in wanted if t not in src.tables]
    if unknown:
        raise ValueError(f"the source has no {', '.join(unknown)} table")
    values_all = {**src.params, **(params or {})}
    con = _Connection(src)
    out: dict[str, pd.DataFrame] = {}
    try:
        for t in wanted:
            sql, values = bind_params(build_query(src, t), values_all)
            df = con.query(sql, values)
            cols = dict(src.tables[t].get("columns") or {})
            missing = [db for db in cols.values() if db not in df.columns]
            if missing:
                raise ValueError(f"{t}: the database result has no column {', '.join(map(str, missing))}")
            if cols:                                     # mapped columns first, then the rest under their own names
                used = set(cols.values())
                rest = [c for c in df.columns if c not in used and c not in cols]
                df = pd.concat([pd.DataFrame({mg: df[db] for mg, db in cols.items()}, index=df.index), df[rest]],
                               axis=1)
            for k, v in dict(src.tables[t].get("constants") or {}).items():
                df[k] = v
            out[t] = df
    finally:
        con.close()
    checks = []
    for t, df in out.items():
        if t not in TABLES:                          # only collar, survey and interval have a contract check here
            continue
        iss = validate(df, t, out.get("collar") if t != "collar" else None)
        if len(iss):
            checks.append(iss.assign(table=t))
    issues = pd.concat(checks, ignore_index=True) if checks else pd.DataFrame(
        columns=["row", "column", "value", "level", "check", "message", "table"])
    return out, issues


def write_source_tables(tables: Mapping[str, pd.DataFrame], issues: pd.DataFrame, out: str | Path) -> dict[str, Path]:
    """Write ``collar.csv``, ``survey.csv``, ``interval.csv`` (those read) and ``source_issues.csv`` into ``out``."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    paths = {}
    for t, df in tables.items():
        paths[t] = out / f"{t}.csv"
        df.to_csv(paths[t], index=False)
    paths["issues"] = out / "source_issues.csv"
    issues.to_csv(paths["issues"], index=False)
    return paths
