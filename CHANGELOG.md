# Changelog

All notable changes. Versions follow `MAJOR.MINOR.PATCH`; see [docs/API.md](docs/API.md) for what each kind of
release may change. Each entry lists **Upgrade notes** when existing scripts need a change.

## Unreleased

## 1.3.1 - 2026-12-14

- The demo mine (`examples/demo_mine`) is now the **Demo Mine** shared with GeoMinePlan and GeoOperate: one
  deposit from resource drilling to six months of open pit, an underground stage, production and monthly F1 / F2 / F3.
  The ore domain is `LENS` (was `VEIN`); the small built-in demo deposit uses the same name.

## 1.3.0 - 2026-12-09

### Added
- **Surpac wireframes**: `minegeo.core.wireframe.read_surpac` reads Surpac binary `.str` / `.dtm` pairs;
  `load_wireframes` takes file paths or patterns (Surpac and Micromine `.tridb`), `inside_any` tests points.
- **Kriging inside wireframes**: the kriging form takes wireframe files; composites and blocks outside them are
  left out and the inside gets a domain name. Also new on the form: grades to estimate (e.g. `Au`), a top-cut, and
  density estimated with the grades when the composites carry it (tonnes then use the block density).
- **Top-cut** on the compositing and kriging forms (`Au_ppm=15`); the uncapped value is kept as `<grade>_uncut`.
- **Density through compositing**: an interval `density` column is composited (mean of the measured part).
- **Run results saved to a DuckDB**: a source file with `results: same` (or a `.duckdb` path) gets every run's CSV
  outputs appended in schema `results` and a row in `results.runs`; never written to Access, ODBC or SQLite.

### Fixed
- Reconciliation's ore rule finds `Au_ppm` when it says `Au_gpt` (and the reverse), like ore polygons.

## 1.2.2 - 2026-12-09

### Changed
- **QC that cannot be judged is left out, not failed.** A CRM with no reference value, SD or result, a blank with no
  result, a duplicate whose original is not found, and samples without a batch are "not judged": they are listed
  with a note but do not count as warnings or fails. A batch whose QC can't be judged at all is "not judged".
- **Connecting a database skips a table that can't be read** and connects the others; the Database card lists
  the tables left out and why.

### Added
- CRM rule with bias and SD together: `check_crm` / `run_qaqc` take `pass_pct` / `crm_pass_pct`, `fail_pct` /
  `crm_fail_pct`, `warn_sd`, `fail_sd`. A CRM fails only when |bias| is over the fail % **and** beyond the fail SD,
  and is a warning when over the pass % and beyond the warning SD. The reference value for the sample's own assay
  method is used first (`method` columns), then the preferred one.
- Batch rule: `batch_crm_fails` (a batch fails at this many failed CRMs or any failed blank; fewer gives "check")
  and `warnings_pass` (CRM warnings do not hold a batch).
- The app's Assay QA/QC form: elements to judge (default Au, Cu, Zn), bias and SD limits (5 % / 10 %, 2 / 3 SD),
  batch fail limit (2 CRMs) and "warnings still pass the batch" (on).

## 1.2.1 - 2026-12-09

### Fixed
- Assay QA/QC crashed (`'<' not supported between instances of 'float' and 'str'`) when some samples have no batch
  number, which is common in real databases (pandas 3 keeps missing values through `astype(str)`). Samples without
  a batch are now grouped as `(no batch)` in the batch summary.

## 1.2.0 - 2026-12-09

### Changed
- **The demo is now a database.** The **Try on demo data** button is gone from every task. Instead, the home
  page has **Connect demo database**, which builds one database (DuckDB, or SQLite without duckdb) from the synthetic
  demo mine, in the MineGeo standard layout, and connects it. Every task then runs with **Run on database**, so the
  demo works exactly like your own database.
- **Run on database fills any input**, not only collar, survey and assays: each empty input is read from the
  database table of the same name (`blocks`, `composites`, `surface_before`, `ore_polygons`, `recon_stages`, ...).
  Filled production templates are written back as template workbooks.
- Database sources may hold any table. `collar`, `survey` and `interval` are still checked against the data
  contract.

### Added
- The coordinate-system field of a task, when left empty, is filled from the connected database's collars (one
  `crs` value), with a note in the result.
- `minegeo.toolkit.demo_db.build_demo_database()` and `demo_tables()` (Experimental).

## 1.1.1 - 2026-12-08

### Fixed
- The app treats `ppm` and `g/t` grades as the same: a form that asks for `Au_gpt` uses `Au_ppm` when that is the
  column in the file (and the other way round), and says so in the result. This applies to cut-off classes, the
  ore rule of ore polygons, ore probability and variograms. Databases often store gold as `Au_ppm`, while the
  forms default to `Au_gpt`.
- When no grade named in a form is in the file, the message now lists the file's grade columns.
- The ore polygon form explains that a local mine grid name is accepted as the coordinate system.

## 1.1.0 - 2026-12-08

### Added
- Database sources ([docs/database_sources.md](docs/database_sources.md)): read the collar, survey and interval
  tables straight from a **DuckDB**, **SQLite**, **Microsoft Access** or **ODBC** database (e.g. SQL Server),
  read-only. A source file (YAML) picks the database `kind` and maps its tables or `SELECT` queries to MineGeo
  columns, with `:name` placeholders filled from `params`. Only single `SELECT` / `WITH` statements are run, every
  connection is read-only, and every table read is checked against the data contract.
  - Python: `minegeo.database.load_source`, `source_from_dict`, `read_source`, `check_select`,
    `write_source_tables` (Beta).
  - Command line: `minegeo db-read source.yaml --out folder [--table ...] [--set name=value]`.
  - App: a **Database** card on the home page picks the database: type (DuckDB, SQLite, Access, ODBC data
    source or source file), **Browse...** for the file (or the list of ODBC data sources), a **Table layout**
    (built-in standard tables, or your own layouts in `<home>/MineGeo/layouts`), and **Recent databases**. Every
    task that needs collar, survey or assays gets a **Run on database** button; new task **Read from a database**
    (stage A).
- Optional extra `duckdb` (`pip install minegeo[duckdb]`).
- The offline installer includes the database extras (duckdb and pyodbc), so the app can connect to DuckDB,
  Access and ODBC databases without internet.
- Running the offline setup again always refreshes MineGeo itself, also when the version number is the same.

## 1.0.0 - 2026-12-08

First public release. The functions marked **Stable** in [docs/API.md](docs/API.md) now follow semantic
versioning: their arguments, output columns and issue codes stay the same across all 1.x releases.

### Added
- Continuous integration (`.github/workflows/ci.yml`):
  - ruff lint and mypy on the typed core
  - tests on Windows and Linux, Python 3.11 and 3.13, with an 89 % branch-coverage floor (90.5 % today)
  - a wheel build installed into a clean Windows environment
- `dev` extra (`pip install -e .[dev]`): pytest-cov, ruff, mypy, build.
- `validate`:
  - new check `mixed_crs`: a collar table with more than one coordinate system (e.g. two UTM zones) is an error.
  - new check `collar_unusable`: the collar table given has no `hole_id` or `depth` column. This used to crash
    with a `KeyError`.
- `composite`:
  - reports overlapping intervals (`overlap`) and empty or inverted intervals (`bad_interval`) as `error` issues.
    Overlaps used to be composited silently, which counted the overlapping length twice.
  - raises `ValueError` naming the missing column when `hole_id`, `from_m` or `to_m` is absent.
- `kriging` raises `ValueError` naming any missing sample or block column. It used to give a bare `KeyError`.
- `read_surface` / `read_esri_ascii`: an empty, headerless or cut-short `.asc` file gives a `ValueError` saying
  what is wrong. It used to give a `KeyError` or a reshape error.
- Docs:
  - [docs/API.md](docs/API.md): stability levels, error conventions, issue codes, exit codes, output tables,
    recommended parameter ranges.
  - [docs/reconciliation.md](docs/reconciliation.md): definitions, default acceptance limits, worked example.
- Tests (103 → 156):
  - kriging against an independent ordinary-kriging solver
  - hand-computed variograms
  - every CLI command and exit code
  - `build_profile` with a fake read-only connection
  - broken and inconsistent inputs
  - every Python example in the docs

- Independent numerical validation: [docs/VALIDATION.md](docs/VALIDATION.md) and
  `validation/run_validation.py`, 21 cases (desurvey, depletion, compositing, kriging, inverse distance,
  variograms, reconciliation) against closed-form solutions, separately written textbook solvers, brute-force
  loops and numerical integration, with stated tolerances and published synthetic inputs. CI re-runs them.
- [docs/EXAMPLES.md](docs/EXAMPLES.md): a runnable, versioned example for every Stable function. CI runs them and
  checks, from the syntax tree, that every Stable function is actually called (not only imported).
- CI tests Python 3.12 as well (3.11, 3.12 and 3.13 on Linux and Windows), matching the package classifiers.
- [docs/API.md](docs/API.md) "Guarantees": numerical precision, coordinate (CRS) behaviour, missing-data and
  failure rules, with tests (`tests/test_guarantees.py`); an HTML API reference built by CI (pdoc).
- Release operations: tag-driven [release workflow](.github/workflows/release.yml) (version and changelog
  check, twine check, tests against the built wheel, GitHub Release with checksums, build provenance when
  public, PyPI trusted publishing when switched on) and [RELEASING.md](RELEASING.md).
- CI: secret scan of every commit (gitleaks and `tools/audit_history.py`), the source archive installed in a
  fresh environment, and every documented example and command run against the installed wheel.
- The source archive now includes the docs, the validation suite, the templates and the demo mine.

- Public-release files: [docs/LIMITATIONS.md](docs/LIMITATIONS.md) (intended use, competent-person
  disclaimer, method assumptions, validation evidence), CONTRIBUTING.md, SECURITY.md, CODE_OF_CONDUCT.md,
  issue and pull-request templates, Dependabot, pip-audit in CI, project URLs, keywords and classifiers.

### Fixed
- `production.check_table` refused a table it had already checked (`cannot insert row, already exists`); the
  rows are now re-numbered.
- The app's demo buttons gave "Please choose a file" when the demo mine is not installed (a plain
  `pip install`); the message now says how to point `MINEGEO_DEMO` at `examples/demo_mine`.
- docs/LIMITATIONS.md: the private desurvey comparison is now stated with its tolerance (< 0.005 m, the rounding
  of the stored coordinates) instead of "0.00 m", and points to the public cases.

### Changed
- The demo mine is on a local mine grid (`LOCAL:MINE_GRID`, origin 10 000 E / 50 000 N) instead of UTM 38N, so
  it lies nowhere real. All results are unchanged apart from the coordinates. CRS examples in help text use
  EPSG:32633.
- `validate` range messages read `>= 0` instead of `0..None`.
- `pyproject.toml` uses the SPDX licence string (`license = "MIT"`). Older setuptools stop building the
  previous form in February 2027.

### Upgrade notes
- `composite` can now return `error` rows in its issues table. Filter on `level == "error"` if you stop on errors.

## 0.5.1 - 2026-12-08
- Demo mine corrected:
  - the resource holes are inclined (−60° toward 270) instead of near-vertical, so they cross the vein
  - both the resource and the grade-control model are estimated by ordinary kriging
- Offline installer: installs to `%USERPROFILE%\MineGeo\app`. The Microsoft Store Python redirects writes under
  AppData, and the setup now detects that.

## 0.5.0 - 2026-12-08
- `qaqc`:
  - CRMs: z-scores, 2 SD / 3 SD rules, the two-beyond-2-SD rule, bias
  - blanks, and duplicates (HARD per type)
  - pass / warning / fail per batch
- `reconciliation.reconcile_period`: the F1 / F2 / F3 / MCF chain for one period, built from both block models,
  two survey surfaces, the ore rule and the mill feed.

## 0.4.0 - 2026-12-08
- `survey`:
  - surfaces from XYZ, ESRI ASCII, DXF and GeoTIFF
  - whole-block and partial-block depletion between surfaces
  - depletion along an underground drive
- `production`: versioned production model (mined fraction per block per period, history file, mined-stage
  parcels), plant recoveries and metallurgical balance.
- `stockpile`: ledger with mass-weighted grades and survey differences.

## 0.3.0 - 2026-12-08
- `gradecontrol`:
  - ore probability (indicator kriging with a confidence term)
  - ore / uncertain / waste for a required probability
  - cut-off and probability sliders in the app
- `digmap`: ore polygons per bench with a minimum mining width (WKT), approval, and tonnes / grade / metal inside
  any polygon or blast outline.

## 0.2.0 - 2026-12-07
- `blockmodel`:
  - ordinary block kriging with an anisotropic nested variogram, kriging variance and slope of regression
  - experimental variograms and a fitted starting model
- `reporting.report_pack`: one Excel workbook with summary, tables and charts.

## 0.1.0 - 2026-12-07
- Data contract with `validate`, minimum-curvature desurvey, compositing, IDW, grade units and contained metal.
- `gradecontrol`: cut-off classes (defaults Au 1 g/t, Cu 1 %, Zn 1 %) and metal equivalent.
- `database`: read-only import profile, Excel import templates, file checks and `db-export` mappings.
- Production Excel templates and checks.
- `reconciliation`: factors between any two stages and the metal waterfall.
- Local browser app (`minegeo app`), command line, and the offline Windows installer.
