"""Command line: ``minegeo app``, ``validate``, ``composite``, ``recon``, ``db-profile``, ``db-template``, ``db-check``,
``db-export``, ``template`` and ``prod-check``.

Exit codes: 0 success, 2 invalid arguments or configuration, 3 invalid input data, 4 processing failure.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

from minegeo import __version__


def _pairs(items: list[str], sep: str, what: str) -> dict[str, str]:
    out = {}
    for it in items:
        if sep not in it:
            raise SystemExit(f"error: {what} {it!r} must look like NAME{sep}VALUE")
        k, v = it.split(sep, 1)
        out[k.strip()] = v.strip()
    return out


def _recon(a) -> int:
    from minegeo.reconciliation import reconcile, waterfall

    grades = _pairs(a.grade, "=", "--grade")
    factors = {}
    for name, pair in _pairs(a.factor, "=", "--factor").items():
        if "/" not in pair:
            raise SystemExit(f"error: --factor {name} must be ACTUAL/REFERENCE")
        actual, reference = (s.strip() for s in pair.split("/", 1))
        factors[name] = (actual, reference)
    table = pd.read_csv(a.table)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    res = reconcile(table, grades, factors)
    res.to_csv(out / "recon_factors.csv", index=False)
    print(f"{len(res)} factor rows -> {out / 'recon_factors.csv'}")
    if a.stages:
        stages = [s.strip() for s in a.stages.split(",")]
        for g, unit in grades.items():
            w = waterfall(table, g, unit, stages)
            w.to_csv(out / f"recon_waterfall_{g}.csv", index=False)
            print(f"waterfall {g} -> {out / f'recon_waterfall_{g}.csv'}")
    return 0


def _db_profile(a) -> int:
    import pyodbc

    from minegeo.database import build_profile, save_profile

    conn = pyodbc.connect(f"DRIVER={{{a.driver}}};SERVER={a.server};DATABASE={a.database};Trusted_Connection=yes;",
                          readonly=True, timeout=30)
    try:
        prof = build_profile(conn, a.table, max_codes=a.max_codes, source=f"{a.server}/{a.database}")
    finally:
        conn.close()
    p = save_profile(prof, a.out)
    n_codes = sum(1 for v in prof["codes"].values() if v is not None)
    print(f"profile of {len(prof['tables'])} tables, {n_codes} code lists -> {p}")
    return 0


def _db_check(a) -> int:
    from minegeo.database import check_file, load_profile

    paths = check_file(a.file, load_profile(a.profile), a.table, a.out)
    print((paths["check"]).read_text(encoding="utf-8"))
    return 0


def _app(a) -> int:
    from minegeo.app import serve

    serve(port=a.port, runs_dir=a.runs, open_browser=not a.no_browser, idle_minutes=a.idle)
    return 0


def _validate(a) -> int:
    from minegeo.core.contract import validate

    df = pd.read_csv(a.file)
    collar = pd.read_csv(a.collar) if a.collar else None
    issues = validate(df, a.table, collar)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    issues.to_csv(out / f"{a.table}_issues.csv", index=False)
    n_err = int((issues.level == "error").sum()) if not issues.empty else 0
    print(f"{a.table}: {len(df)} rows, {n_err} errors, {len(issues) - n_err} warnings/info -> "
          f"{out / (a.table + '_issues.csv')}")
    return 3 if n_err else 0


def _composite(a) -> int:
    from minegeo.blockmodel import composite
    from minegeo.core.drillhole import add_xyz

    iv = pd.read_csv(a.intervals)
    comps, issues = composite(iv, a.length, by_domain=not a.no_domain, residual=a.residual,
                              min_coverage=a.min_coverage)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    if a.collar and a.survey:
        comps, ds_issues = add_xyz(comps, pd.read_csv(a.collar), pd.read_csv(a.survey))
        ds_issues.to_csv(out / "desurvey_issues.csv", index=False)
    comps.to_csv(out / "composites.csv", index=False)
    issues.to_csv(out / "composite_issues.csv", index=False)
    print(f"{len(iv)} intervals -> {len(comps)} composites of ~{a.length:g} m ({a.residual}) -> "
          f"{out / 'composites.csv'}; {len(issues)} issues")
    return 0


def _db_export(a) -> int:
    from minegeo.database import export_file

    res = export_file(a.file, a.mapping, a.out, profile_path=a.profile,
                      constants=_pairs(a.set, "=", "--set") if a.set else None)
    line = f"{res['rows']} rows -> {res['export']}"
    if "n_ready" in res:
        line += f"; {res['n_ready']} ready to import ({res['ready'].name}), {res['n_held']} held"
    print(line)
    return 3 if res.get("n_held") else 0


def _db_read(a) -> int:
    from minegeo.database import read_source, write_source_tables

    tables, issues = read_source(a.source, a.table, _pairs(a.set, "=", "--set") if a.set else None)
    paths = write_source_tables(tables, issues, a.out)
    n_err = int((issues["level"] == "error").sum()) if len(issues) else 0
    print("; ".join(f"{t} {len(df)} rows" for t, df in tables.items()) + f" -> {Path(a.out)}; "
          f"{len(issues)} issues ({n_err} errors) in {paths['issues'].name}")
    return 3 if n_err else 0


def _db_template(a) -> int:
    from minegeo.database import load_profile, write_import_template

    prof = load_profile(a.profile)
    out = Path(a.out)
    for t in a.table:
        p = write_import_template(prof, t, out / f"{t}_import_template.xlsx", exclude=a.exclude or ())
        print(f"{t} import template -> {p}")
    return 0


def _template(a) -> int:
    from minegeo.production import TABLES, write_template

    elements = [tuple(v.strip() for v in pair) for pair in _pairs(a.element, "=", "--element").items()] \
        if a.element else None
    tables = sorted(TABLES) if a.table == "all" else [a.table]
    out = Path(a.out)
    for t in tables:
        kw = {"elements": elements} if elements else {}
        p = write_template(t, out / f"minegeo_{t}_template.xlsx", example=not a.no_example, **kw)
        print(f"{t} template -> {p}")
    return 0


def _prod_check(a) -> int:
    from minegeo.production import metallurgical_balance, read_template
    from minegeo.stockpile import run_ledger

    chk = read_template(a.file, a.table, a.sheet)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    chk.ready.to_csv(out / f"{chk.table}_ready.csv", index=False)
    chk.held.to_csv(out / f"{chk.table}_held.csv", index=False)
    chk.issues.to_csv(out / f"{chk.table}_issues.csv", index=False)
    lines = [f"MineGeo check of {a.file} (table {chk.table}, sheet {a.sheet})",
             f"rows: {len(chk.data)}  ready: {len(chk.ready)}  held: {len(chk.held)}", ""]
    extra = None
    if chk.table == "met_balance" and not chk.ready.empty:
        extra, more = metallurgical_balance(chk.ready, a.tolerance)
        extra.to_csv(out / "met_balance_recovery.csv", index=False)
    elif chk.table == "stockpile" and not chk.ready.empty:
        extra, more = run_ledger(chk.ready)
        extra.to_csv(out / "stockpile_ledger.csv", index=False)
    else:
        more = pd.DataFrame()
    for _, i in chk.issues.iterrows():
        where = f"row {int(i.row)}" if pd.notna(i.row) else "file"
        lines.append(f"[{i.level}] {where}: {i.message}")
    for _, i in more.iterrows():
        lines.append(f"[{i.level}] {i.message}")
    if chk.issues.empty and more.empty:
        lines.append("no issues")
    text = "\n".join(lines)
    (out / f"{chk.table}_check.txt").write_text(text + "\n", encoding="utf-8")
    print(text)
    return 3 if len(chk.held) else 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="minegeo", description="Daily mine geology workflows.")
    p.add_argument("--version", action="version", version=f"minegeo {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    r = sub.add_parser("recon", help="reconciliation factors between stages")
    r.add_argument("table", help="CSV with period, stage, dry_t and grade columns")
    r.add_argument("--grade", action="append", required=True, help="grade column and unit, e.g. Au=g/t")
    r.add_argument("--factor", action="append", required=True, help="e.g. F1=gc_model/reserve_model")
    r.add_argument("--stages", help="comma-separated stage order for the metal waterfall")
    r.add_argument("--out", required=True, help="output folder")
    r.set_defaults(func=_recon)

    d = sub.add_parser("db-profile", help="build an import profile from a SQL Server database (read-only)")
    d.add_argument("--server", required=True)
    d.add_argument("--database", required=True)
    d.add_argument("--table", action="append", required=True, help="table to profile (repeat)")
    d.add_argument("--driver", default="ODBC Driver 17 for SQL Server")
    d.add_argument("--max-codes", type=int, default=5000, dest="max_codes")
    d.add_argument("--out", required=True, help="profile YAML to write")
    d.set_defaults(func=_db_profile)

    c = sub.add_parser("db-check", help="check an import file against a profile")
    c.add_argument("file", help="CSV or Excel file to check")
    c.add_argument("--profile", required=True)
    c.add_argument("--table", required=True)
    c.add_argument("--out", required=True, help="output folder")
    c.set_defaults(func=_db_check)

    ap = sub.add_parser("app", help="open the MineGeo app in the browser (local, offline)")
    ap.add_argument("--port", type=int, default=8560)
    ap.add_argument("--runs", help="runs folder (default: <home>/MineGeo/runs)")
    ap.add_argument("--no-browser", action="store_true", dest="no_browser")
    ap.add_argument("--idle", type=float, default=30.0, help="stop after this many idle minutes")
    ap.set_defaults(func=_app)

    v = sub.add_parser("validate", help="check a CSV against the MineGeo data contract (exit 3 on errors)")
    v.add_argument("file")
    v.add_argument("--table", required=True, choices=["collar", "survey", "interval", "block", "polygon"])
    v.add_argument("--collar", help="collar CSV, to check survey / interval holes and depths")
    v.add_argument("--out", required=True, help="output folder")
    v.set_defaults(func=_validate)

    cp = sub.add_parser("composite", help="composite sample intervals to a fixed length")
    cp.add_argument("intervals", help="interval CSV (hole_id, from_m, to_m, grade columns, optional domain)")
    cp.add_argument("--length", type=float, required=True, help="composite length, m")
    cp.add_argument("--residual", choices=["equal", "keep", "drop"], default="equal")
    cp.add_argument("--min-coverage", type=float, default=0.5, dest="min_coverage")
    cp.add_argument("--no-domain", action="store_true", dest="no_domain", help="do not break at domain changes")
    cp.add_argument("--collar", help="collar CSV: add composite mid-point coordinates")
    cp.add_argument("--survey", help="survey CSV (with --collar)")
    cp.add_argument("--out", required=True, help="output folder")
    cp.set_defaults(func=_composite)

    de = sub.add_parser("db-export", help="export a MineGeo table as a database import file (exit 3 if rows held)")
    de.add_argument("file", help="MineGeo CSV (collar, survey, interval ...)")
    de.add_argument("--mapping", required=True, help="export mapping YAML")
    de.add_argument("--profile", help="database profile, to check the rows")
    de.add_argument("--set", action="append", help="constant for this run, e.g. DataSet=PRJ1 (repeat)")
    de.add_argument("--out", required=True, help="output folder")
    de.set_defaults(func=_db_export)

    dr = sub.add_parser("db-read", help="read collar, survey and intervals from a database (read-only; exit 3 on "
                        "data errors)")
    dr.add_argument("source", help="source file (YAML): database kind duckdb/sqlite/access/odbc and table mapping")
    dr.add_argument("--table", action="append", choices=["collar", "survey", "interval"],
                    help="table to read (repeat; default: all in the source file)")
    dr.add_argument("--set", action="append", help="value for a :name in the queries, e.g. dataset=PRJ1 (repeat)")
    dr.add_argument("--out", required=True, help="output folder")
    dr.set_defaults(func=_db_read)

    dt_ = sub.add_parser("db-template", help="write Excel import templates from a profile")
    dt_.add_argument("--profile", required=True)
    dt_.add_argument("--table", action="append", required=True, help="table (repeat)")
    dt_.add_argument("--exclude", action="append", help="column to leave out, e.g. Load_Date (repeat)")
    dt_.add_argument("--out", required=True, help="output folder")
    dt_.set_defaults(func=_db_template)

    t = sub.add_parser("template", help="write an Excel template for a production table")
    t.add_argument("table", choices=["movements", "stockpile", "mill_feed", "met_balance", "all"])
    t.add_argument("--element", action="append", help="grade column element and unit, e.g. Au=g/t (repeat)")
    t.add_argument("--no-example", action="store_true", dest="no_example", help="leave out the Example sheet")
    t.add_argument("--out", required=True, help="output folder")
    t.set_defaults(func=_template)

    k = sub.add_parser("prod-check", help="check a filled production template (exit 3 if rows are held)")
    k.add_argument("file", help="filled .xlsx template")
    k.add_argument("--table", help="table name if the file is not a MineGeo template")
    k.add_argument("--sheet", default="Data")
    k.add_argument("--tolerance", type=float, default=5.0, help="metallurgical balance tolerance, %%")
    k.add_argument("--out", required=True, help="output folder")
    k.set_defaults(func=_prod_check)
    return p


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    try:
        return a.func(a)
    except (KeyError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 3
    except Exception as exc:  # noqa: BLE001 - report any processing failure with its own exit code
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 4


if __name__ == "__main__":
    raise SystemExit(main())
