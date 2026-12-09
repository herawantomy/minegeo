# Reading data straight from a database

> **Try it first with the demo database.** Press **Connect demo database** on the app's home page. MineGeo builds
> a database from the synthetic demo mine (DuckDB, or SQLite without the duckdb package) and connects it. It
> holds a table for every task input: `collar`, `survey`, `interval`, `composites`, `gc_composites`, `blocks`,
> `gc_blocks`, `surface_before`, `surface_after`, `ore_polygons`, `recon_stages`, `stockpile_template`,
> `mill_template`, QA/QC tables and more. Every task then runs with **Run on database**. The same tables can be made
> from Python with `minegeo.toolkit.demo_db.build_demo_database(path, "examples/demo_mine")`.

MineGeo can read the **collar**, **survey** and **interval** (sample and assay) tables straight from a database,
instead of from CSV files. Four kinds of database are supported:

| `kind` | Database | Opened with | Needs |
|---|---|---|---|
| `duckdb` | a DuckDB file (`.duckdb`) | DuckDB, read-only | `pip install minegeo[duckdb]` |
| `sqlite` | a SQLite file (`.sqlite`, `.db`) | Python's sqlite3, read-only | nothing extra |
| `access` | a Microsoft Access file (`.mdb`, `.accdb`) | the Access ODBC driver, read-only | `pip install minegeo[db]` and the "Microsoft Access Driver (*.mdb, *.accdb)" (64-bit with 64-bit Python) |
| `odbc` | any ODBC database, e.g. SQL Server | pyodbc, read-only | `pip install minegeo[db]` and the database's ODBC driver |

**MineGeo only reads.** Every connection is opened read-only, and every query must be a single `SELECT` (or
`WITH ... SELECT`) statement. A query containing `INSERT`, `UPDATE`, `DELETE`, `DROP`, `CREATE`, `SELECT ... INTO`
or a second statement is refused before it is sent.

## The source file

A source file (YAML) says which database to open and how its tables become MineGeo tables. Each table is either
a database table (`from`, with an optional `where`) or a full `query`. `columns` maps MineGeo column names
(left) to database column names (right). Database columns that you don't map are kept under their own names.
`constants` adds the same value to every row. Values in `params` fill the `:name` placeholders, and you can
change them for each run.

```yaml
name: Mine database (copy)
database:
  kind: duckdb
  path: mine_copy.duckdb               # relative to this source file, or a full path
params:
  project: PRJ1
tables:
  collar:
    from: holes
    where: project = :project
    columns: {hole_id: HoleID, x: East, y: North, z: RL, depth: MaxDepth, azimuth: Azimuth, dip: Dip}
    constants: {crs: "EPSG:32633"}
  survey:
    from: surveys
    where: project = :project
    columns: {hole_id: HoleID, depth: Depth, azimuth: Azimuth, dip: Dip}
  interval:
    query: >
      SELECT s.HoleID, s.DepthFrom, s.DepthTo, s.SampleID, a.Au, a.Cu
      FROM samples s LEFT JOIN assays a ON a.SampleID = s.SampleID
      WHERE s.project = :project
    columns: {hole_id: HoleID, from_m: DepthFrom, to_m: DepthTo, sample_id: SampleID, Au_ppm: Au, Cu_pct: Cu}
```

### Saving run results

Add `results: same` to a DuckDB source file (or `results: path/to/results.duckdb`) and every task that runs with
**Run on database** also appends its CSV outputs to that DuckDB: one table per task and output in the schema
`results` (for example `results.kriging__block_model_ok`, `results.recon_chain__recon_factors`), each row with
the `run` and `dataset`, plus one row per run in `results.runs`. The run folder is still written as before. Results
are only ever written to a `.duckdb` file: an Access, ODBC or SQLite source is never written to.

Name the grade columns `<Element>_<unit>`, for example `Au_ppm`, `Au_gpt` or `Cu_pct` (see
[data_contract.md](data_contract.md)), so that MineGeo knows their units.

### The `database` block for each kind

```yaml
database: {kind: duckdb, path: C:/data/mine_copy.duckdb}
database: {kind: sqlite, path: C:/data/mine.sqlite}
database: {kind: access, path: C:/data/old_project.accdb}
database:
  kind: odbc
  connection: "DRIVER={ODBC Driver 17 for SQL Server};SERVER=MYSERVER\\INSTANCE;DATABASE=MYDB;Trusted_Connection=yes"
```

For `access` and `odbc`, MineGeo puts table and column names in `[brackets]`. For `duckdb` and `sqlite` it uses
`"quotes"`. Write `from`, `where` and `query` in the database's own SQL dialect, including a schema name where
needed (`dbo.holes`).

Keep passwords out of source files. Use Windows authentication (`Trusted_Connection=yes`) where you can. A source
file that names a real database, its tables or its datasets belongs on your own computer, not in a public
repository.

## Using it

**In the app.** The **Database** card at the top of the home page connects a database:

1. **Database type**: DuckDB file, SQLite file, Microsoft Access file, ODBC data source (e.g. SQL Server), or a
   source file (.yaml).
2. **Browse...** opens the file dialog to choose the database file. For ODBC, choose a data source from the list
   (the ODBC data sources set up on this computer) or type a connection string.
3. **Table layout**: how the database's tables map to collar, survey and assays. *MineGeo standard tables* is
   for a database with tables named `collar`, `survey` and `interval` that already use MineGeo column names.
   Your own layouts are `.yaml` files in `<home>/MineGeo/layouts`. They look like a source file without the
   `database` block, so the same layout works for every copy of the same kind of database.
4. **Connect** reads every table once, shows the row counts and remembers the database. **Recent databases**
   reconnects with one click, and the values in `params` (e.g. a dataset or project) can be changed on the card.

Every task then has a **Run on database** button. Each input you leave empty is read from the database table of the
same name (`collar`, `survey`, `interval` for assays, `blocks`, `composites`, ...), and the copy used is saved in
the run folder. A coordinate-system field left empty is filled from the database collars when they all carry one
`crs` value. The task **Read from a
database** (stage A) saves the tables as CSV files and checks them against the data contract.

**From the command line:**

```bat
minegeo db-read source.yaml --out from_db
minegeo db-read source.yaml --table collar --set project=PRJ2 --out from_db_prj2
```

This writes `collar.csv`, `survey.csv`, `interval.csv` and `source_issues.csv`, and exits with code 3 when the
data has errors.

**From Python:**

```python
import sqlite3

import pandas as pd
from minegeo.database import read_source, source_from_dict

con = sqlite3.connect("mine.sqlite")                       # a small example database
pd.DataFrame({"HoleID": ["H1"], "East": [100.0], "North": [500.0], "RL": [50.0], "MaxDepth": [30.0]}).to_sql(
    "holes", con, index=False)
pd.DataFrame({"HoleID": ["H1", "H1"], "FromM": [0.0, 1.0], "ToM": [1.0, 2.0], "Au": [0.4, 2.1]}).to_sql(
    "samples", con, index=False)
con.commit()
con.close()

source = source_from_dict({
    "database": {"kind": "sqlite", "path": "mine.sqlite"},
    "tables": {
        "collar": {"from": "holes", "columns": {"hole_id": "HoleID", "x": "East", "y": "North", "z": "RL",
                                                "depth": "MaxDepth"}, "constants": {"crs": "EPSG:32633"}},
        "interval": {"from": "samples", "columns": {"hole_id": "HoleID", "from_m": "FromM", "to_m": "ToM",
                                                    "Au_ppm": "Au"}},
    },
})
tables, issues = read_source(source)                       # MineGeo tables + the data-contract check
assert tables["interval"]["Au_ppm"].tolist() == [0.4, 2.1]
assert not (issues["level"] == "error").any()
```
