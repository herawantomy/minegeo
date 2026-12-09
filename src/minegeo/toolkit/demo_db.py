"""The demo database: every demo input of the app in one database file, in the MineGeo standard layout.

Each table is named after the app input it fills (``collar``, ``survey``, ``interval``, ``blocks``, ``gc_blocks``,
``surface_before`` ...) and uses MineGeo column names, so the database connects with a source file that just says
``from: <table>`` for each table. The tables are made from the synthetic demo mine (``examples/demo_mine``, which
the offline installer copies to the PC); without it, from the small built-in demo deposit (drillholes and QA/QC
only). Nothing in it is real.

The file is DuckDB when the ``duckdb`` package is installed, otherwise SQLite (always available).
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd
import yaml

# table name -> file in the demo mine (CSV, or "file.xlsx:Sheet" for a filled production template)
DEMO_MINE_TABLES = {
    "collar": "data/resource_collar.csv",
    "survey": "data/resource_survey.csv",
    "interval": "data/resource_assay.csv",
    "gc_collar": "data/gc_collar.csv",
    "gc_survey": "data/gc_survey.csv",
    "gc_interval": "data/gc_assay.csv",
    "composites": "results/resource_composites.csv",
    "gc_composites": "results/gc_composites.csv",
    "blocks": "data/bm_resource.csv",
    "gc_blocks": "data/bm_gc.csv",
    "surface_before": "data/op_survey_week0.csv",
    "surface_after": "data/op_survey_week1.csv",
    "ore_polygons": "data/ore_polygons.csv",
    "recon_stages": "results/recon_stages.csv",
    "recon_factors": "results/recon_factors.csv",
    "stockpile_ledger": "results/stockpile_ledger.csv",
    "met_balance_recovery": "results/met_balance_recovery.csv",
    "stockpile_template": "data/demo_stockpile.xlsx:Data",
    "mill_template": "data/demo_mill_feed.xlsx:Data",
}
# app inputs whose table has another name (the app's "assay" input is the interval table)
INPUT_TABLE = {"assay": "interval"}
# tables that hold a filled production template, and the template type they are written back as
TEMPLATE_TABLES = {"stockpile_template": "stockpile", "mill_template": "mill_feed"}
DEMO_NAME = "MineGeo demo database"


def demo_tables(demo_mine: str | Path | None = None) -> dict[str, pd.DataFrame]:
    """The demo tables: from the demo mine folder when it holds data, otherwise from the built-in demo deposit."""
    from minegeo.toolkit.demo import demo_deposit, demo_qaqc

    out: dict[str, pd.DataFrame] = {}
    folder = Path(demo_mine) if demo_mine else None
    if folder is not None and (folder / "data").exists():
        for table, rel in DEMO_MINE_TABLES.items():
            path, _, sheet = rel.partition(":")
            if not (folder / path).exists():
                continue
            out[table] = (pd.read_excel(folder / path, sheet_name=sheet) if sheet else pd.read_csv(folder / path))
    else:
        dep = demo_deposit()
        out.update(collar=dep["collar"], survey=dep["survey"], interval=dep["assay"])
    qa = demo_qaqc()
    out["qaqc_assays"], out["qaqc_certificates"] = qa["assays"], qa["certificates"]
    return out


def build_demo_database(path: str | Path, demo_mine: str | Path | None = None) -> tuple[Path, Path]:
    """Write the demo database and its source file next to it.

    Args:
        path: database file to write (``.duckdb``; written as SQLite with a ``.sqlite`` suffix when the duckdb
            package is not installed). An existing file is replaced.
        demo_mine: the demo mine folder (``examples/demo_mine``); ``None`` uses the built-in demo deposit.

    Returns:
        ``(database file, source file)``; the source file connects every table.
    """
    tables = demo_tables(demo_mine)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        import duckdb
    except ImportError:
        duckdb = None
    if duckdb is None:
        path = path.with_suffix(".sqlite")
    tmp = path.with_name(path.name + ".building")
    if tmp.exists():
        tmp.unlink()
    if duckdb is not None:
        con = duckdb.connect(str(tmp))
        for name, df in tables.items():
            con.register("_df", df)
            con.execute(f'CREATE TABLE "{name}" AS SELECT * FROM _df')
            con.unregister("_df")
        con.close()
        kind = "duckdb"
    else:
        con = sqlite3.connect(tmp)
        for name, df in tables.items():
            df.to_sql(name, con, index=False)
        con.commit()
        con.close()
        kind = "sqlite"
    tmp.replace(path)
    source = path.with_name(path.stem + "_source.yaml")
    spec = {"name": DEMO_NAME, "database": {"kind": kind, "path": path.name},
            "tables": {t: {"from": t} for t in tables}}
    source.write_text("# Made by MineGeo: the demo database (synthetic data, MineGeo standard layout).\n"
                      + yaml.safe_dump(spec, sort_keys=False), encoding="utf-8")
    return path, source
