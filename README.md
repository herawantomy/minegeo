# MineGeo

**Open-source Python toolkit for mine geology and grade control.**

[![CI](https://github.com/herawantomy/minegeo/actions/workflows/ci.yml/badge.svg)](https://github.com/herawantomy/minegeo/actions/workflows/ci.yml)
[![Python 3.11 | 3.12 | 3.13](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-blue)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Validation: 21 independent cases](https://img.shields.io/badge/validation-21%20independent%20cases-brightgreen)](docs/VALIDATION.md)
[![Latest release](https://img.shields.io/github/v/release/herawantomy/minegeo?label=release)](https://github.com/herawantomy/minegeo/releases)

![MineGeo app home: the five stages from drillhole data to reconciliation, connected to the synthetic demo database](docs/images/app_home.png)

![Reconciliation for a period run on the demo database: F1 tonnage, grade and metal factors and a report pack](docs/images/reconciliation_result.png)

MineGeo covers the daily work of a mine geologist, from drillhole data to the month-end reconciliation, in plain,
transparent Python:

- **drillhole data:** read straight from a DuckDB, SQLite, Access or ODBC database (read-only), or from CSV;
  validation, minimum-curvature desurvey and compositing
- **assay QA/QC:** CRMs, blanks and duplicates, with a pass/fail per batch
- **block models:** variograms, ordinary kriging and inverse distance
- **grade control:** ore/waste classification, metal equivalents and ore probability
- **digmaps and depletion:** ore polygons and survey depletion
- **production:** templates, a stockpile ledger and the metallurgical balance
- **reconciliation:** F1 / F2 / F3 factors, with a report pack in Excel

It runs on an ordinary Windows or Linux PC, from Python, the command line, or a local browser app that works
offline.

**Why MineGeo**

- **Transparent:** every result can be traced to plain-text code and a run folder holding its inputs, settings,
  outputs and issues. Nothing is a black box.
- **Checked:** 21 independent numerical validation cases are compared against closed-form solutions and
  separately written solvers ([docs/VALIDATION.md](docs/VALIDATION.md)). More than 250 tests run on Linux and
  Windows on every change.
- **Safe with data:** a missing value is never read as zero, input files are never modified, and data problems
  come back as an issues table instead of a crash.
- **Ready to use:** it includes Excel templates for production data, an offline installer, and the synthetic Demo Mine
  (shared with GeoMinePlan and GeoOperate) that runs the whole chain.

## Quick start

```bat
pip install git+https://github.com/herawantomy/minegeo.git
minegeo app
```

`minegeo app` opens the browser app at `http://127.0.0.1:8560`. Press **Connect demo database** on the home page:
a synthetic mine with drillholes, block models, surveys and production data. Every task then runs with **Run on
database**. To use MineGeo from Python instead:

```python
from minegeo.blockmodel import composite, kriging, make_grid, parse_variogram
from minegeo.core.contract import validate
from minegeo.core.drillhole import add_xyz
from minegeo.toolkit import demo_deposit

data = demo_deposit()                                         # synthetic gold vein: collar, survey, assays
issues = validate(data["assay"], "interval", data["collar"])  # problems come back as rows, never a crash
comps, _ = composite(data["assay"], 2.0)                      # 2 m composites, breaking at domain changes
comps, _ = add_xyz(comps, data["collar"], data["survey"])     # minimum-curvature desurvey
blocks = make_grid((comps.x.min(), comps.y.min(), comps.z.min()), (10, 10, 5), (12, 12, 10))
model = parse_variogram("nugget=0.3; sph 0.7 60/40/15")
estimate = kriging(blocks, comps, model, ["Au_gpt"])          # ordinary block kriging, variance and slope
print(estimate[["x", "y", "z", "Au_gpt", "kv", "slope"]].dropna().head())
```

[docs/EXAMPLES.md](docs/EXAMPLES.md) has a runnable example for every Stable function.

## What is in the box

Version: **1.3.0**. The functions marked Stable in [docs/API.md](docs/API.md) keep their arguments and outputs
across all 1.x releases; Beta and Experimental parts may still change in a minor release. The
app's home tiles follow the workflow stages: A data, B geology and grade, C mining decisions, D production, and
E reconcile and report.

| Module | Stage | Status | What it does |
|---|---|---|---|
| `minegeo.core` | all | works | Data contract (collar, survey, interval, block, polygon: columns, units, checks; see `docs/data_contract.md`); minimum-curvature desurvey; grade units and contained metal; wireframes (read `.tridb` solids/surfaces, closure check, point-in-solid, surface elevation) |
| `minegeo.database` | A | works | Builds an import profile from a database's own schema and code lists (read-only), writes Excel import templates from it (exact column names, drop-downs from the code lists), and checks filled files before loading |
| `minegeo.qaqc` | A | works | CRMs (z-scores, 2 SD / 3 SD rules, two-beyond-2-SD rule, bias), blanks (limit per grade), duplicates (HARD per duplicate type, near-detection pairs not judged), pass / warning / fail per batch |
| `minegeo.blockmodel` | B | works (part) | Down-hole compositing (fixed length, domain breaks, coverage rule, equal / keep / drop residual); regular block grids; IDW by domain ("Simple" level); ordinary block kriging with an anisotropic nested variogram, search ellipsoid, discretisation, kriging variance and slope of regression ("Standard"); experimental variograms and a fitted starting model ("Expert") |
| `minegeo.gradecontrol` | B-C | works | Cut-off classes (any grade above its cut-off - defaults Au 1 g/t, Cu 1 %, Zn 1 % - or one metal equivalent from prices x recoveries x payables); tonnes, grade and metal per class. Ore probability (indicator kriging with a distance-confidence term): ore / uncertain / waste for a required probability, with cut-off and probability sliders on a bench plan in the app |
| `minegeo.digmap` | C | works | Ore polygons proposed per bench with a minimum mining width (outlines as WKT for QGIS, holes kept), draft until approved (name, date, comment); tonnes, grade and metal inside any polygon or blast outline, split by block class |
| `minegeo.survey` | D | works | Survey surfaces from XYZ / CSV, ESRI ASCII grid, DXF (3DFACE, POINT, VERTEX, LWPOLYLINE) or GeoTIFF (with rasterio), gridded when scattered; depletion between two open-pit surfaces (block-centre or partial blocks) and along an underground drive |
| `minegeo.production` | D | works | Production data contract and Excel templates (truck movements, stockpile movements, mill feed, metallurgical balance) with checks; mill feed as a reconciliation stage; plant recoveries and balance check; versioned production model (mined part of every block per period, one file per period plus history, mined-stage parcels for reconciliation) |
| `minegeo.stockpile` | D-E | works (part) | Stockpile ledger: running tonnes and mass-weighted grade, reclaims carry the average grade, survey differences. Blending planned |
| `minegeo.reconciliation` | E | works | Reconciliation factors (tonnage, grade, metal) between any two stages, mass-weighted roll-up, metal waterfall, and the chain for one period (resource and GC model ore in the surveyed volume vs mined and mill: F1, F2, F3, MCF) |
| `minegeo.reporting` | E | works | Report pack: one Excel workbook with a summary (headline numbers, notes, sign-off), every result table and charts (reconciliation factors, tonnes per class, stockpile balance, recoveries) |
| `minegeo.toolkit` | all | works (part) | Synthetic demo deposit (open-pit gold vein, fixed seed) |
| `minegeo.app` | all | works | Local browser app: home tiles per stage, a form per task, demo data, run folders, repeat last run |

## Offline installer

`installer/build_installer.py` builds a folder with `Setup_MineGeo.bat`, a Python 3.13 installer, every wheel MineGeo
needs and the demo-mine data. On the target PC the user runs `Setup_MineGeo.bat` once - no internet, no
administrator rights: Python 3.13 for the current user if missing, a private environment in
`%USERPROFILE%\MineGeo\app` (not AppData: the Microsoft Store Python redirects it), MineGeo from the folder's wheels, the demo data and a "MineGeo" desktop shortcut.
Running it again updates MineGeo; runs and settings are kept.

```bat
python installer/build_installer.py --python-exe python-3.13.x-amd64.exe --wheels <wheel folder> --out dist
```

## Export to a database

`minegeo db-export` turns a MineGeo collar, survey or interval file into a database import file through an export
mapping (YAML: database column = MineGeo column, code translations, constants) and checks it like `db-check`.
Mappings that name a real database belong next to its private profile, not in this repository.

```bat
minegeo db-export collar.csv --mapping collar_mapping.yaml --profile profile.yaml --set DataSet=PRJ1 --out export_out
```

> **Intended use.** MineGeo supports qualified geologists in daily mine geology work. Results are not a
> Mineral Resource or Ore Reserve estimate, and are not certified for public reporting. Any result used for
> planning, financial decisions or reporting must be reviewed by a Competent / Qualified Person. Read
> [docs/LIMITATIONS.md](docs/LIMITATIONS.md) for the assumptions and limits of each method.

## Documentation

- [docs/LIMITATIONS.md](docs/LIMITATIONS.md): intended use, disclaimer, the assumptions behind kriging, ore
  probability and reconciliation, and the validation evidence
- [docs/VALIDATION.md](docs/VALIDATION.md): independent numerical checks of desurvey, depletion, compositing,
  kriging, variograms and reconciliation, with methods, tolerances, results and the synthetic input data
- [docs/API.md](docs/API.md): which functions are Stable, Beta or Experimental, how problems are reported
  (issue tables, exceptions, exit codes), precision, coordinate and missing-data rules, the main output tables
  and recommended parameter ranges; CI also builds an HTML reference of every function
- [docs/EXAMPLES.md](docs/EXAMPLES.md): a runnable example for every Stable function
- [docs/database_sources.md](docs/database_sources.md): read collar, survey and assays straight from a DuckDB,
  SQLite, Access or ODBC database (read-only), in the app or with `minegeo db-read`
- [docs/reconciliation.md](docs/reconciliation.md): stages, F1 / F2 / F3 / MCF definitions, default acceptance
  limits and a worked example
- [docs/data_contract.md](docs/data_contract.md): columns, units and checks of every input table
- [CHANGELOG.md](CHANGELOG.md): what changed in each version and what to update when upgrading

## Install (development) and checks

```bat
python -m pip install -e .[db,dev]
ruff check src tests
mypy --no-site-packages
pytest --cov=minegeo --cov-branch
```

Every push runs the same checks on GitHub Actions (`.github/workflows/ci.yml`): lint and types, tests on Windows
and Linux with Python 3.11, 3.12 and 3.13 with a branch-coverage floor, and a wheel build installed into a clean
Windows environment. The tests include kriging checked against an independent textbook solver, hand-computed
variograms, every command-line command and its exit codes, broken and inconsistent inputs, and every Python
example in the docs.

## The app

Double-click `Start_MineGeo.bat` (or run `minegeo app`). The app opens in the browser at `http://127.0.0.1:8560`:
a **Database** card (connect the demo database or your own: DuckDB, SQLite, Access or ODBC), five tiles for the
stages, a form for each task with **Run on database**, and **Repeat last run**. It runs on
this computer only, makes no internet calls and stops by itself 30 minutes after the page is closed.

Every run gets its own folder (default `<home>/MineGeo/runs/<date_time>_<task>/`) holding a copy of the input
files, the settings (`run.json`), every output, `issues.csv` and `log.txt`. Runs that fail end in `_failed`;
the original files are never changed.

## Command line

```bat
minegeo validate collar.csv --table collar --out check_out
minegeo validate assays.csv --table interval --collar collar.csv --out check_out
minegeo composite assays.csv --length 2 --collar collar.csv --survey survey.csv --out comp_out
minegeo recon stages.csv --grade Au=g/t --factor F1=gc_model/reserve_model --factor F2=mill/gc_model --out recon_out
minegeo db-read source.yaml --out from_db
minegeo db-profile --server MYSERVER\INSTANCE --database MYDB --table tblDHSamp --out profile.yaml
minegeo db-template --profile profile.yaml --table tblDHSamp --exclude Load_Date --out templates_out
minegeo db-check samples.csv --profile profile.yaml --table tblDHSamp --out check_out
minegeo template all --out templates
minegeo prod-check filled_mill_feed.xlsx --out check_out
```

## Demo mine

`examples/demo_mine` is the **Demo Mine**, one synthetic gold-silver mine shared with GeoMinePlan (pit and stope
design) and GeoOperate (haulage), from the first drillhole to the reconciled month: 91 resource holes with QAQC
(CRMs, blanks, duplicates), a kriged resource model, grade-control drilling and a GC model on every ore bench, a
six-month open pit with weekly surveys and ore polygons, then an underground stage below the pit, truck movements from
the simulated haulage plan, stockpile, mill feed, metallurgical balance and monthly F1 / F2 / F3. The "true" grade is
known everywhere, so every model's bias can be measured. See [examples/demo_mine/README.md](examples/demo_mine/README.md);
the check report is `examples/demo_mine/results/demo_mine_check.md`. All data are made up.

## Production templates

`templates/` holds one Excel template per production table. Each has a `Read me` sheet (purpose, who fills it,
rules, every column with unit and allowed values), a `Data` sheet with drop-down lists and range checks, an
`Example` sheet with synthetic rows, and a `Lists` sheet of codes that a site may extend.

| Template | Filled by | How often | Used for |
|---|---|---|---|
| `minegeo_movements_template.xlsx` | Mining / dispatch | Every shift | Mined tonnes per source and destination |
| `minegeo_stockpile_template.xlsx` | Mine geology / survey | Every movement | Stockpile ledger and reclaim grades |
| `minegeo_mill_feed_template.xlsx` | Process plant | Every shift or day | Mill stage in reconciliation (F2, F3) |
| `minegeo_met_balance_template.xlsx` | Plant / metallurgy | Monthly | Recovery per element and product, balance check |

Grade columns are named `<element>_<unit>` (`Au_gpt`, `Cu_pct`); choose the elements with
`minegeo template all --element Au=g/t --element Cu=% --out templates`. `prod-check` writes the ready rows, held
rows, issues, and for stockpile and metallurgical-balance files the ledger or recovery table; it exits with code 3
when rows are held.

`db-profile` only runs `SELECT` statements. Profiles built from a real database contain its code lists:
keep them out of version control (`*.profile.yaml` and `private/` are ignored).

## Rules

- Units are explicit; a missing value is never treated as zero.
- Grades are always mass-weighted; ratios with a zero or missing denominator are reported as unavailable.
- Inputs are never modified; outputs go to the folder you name.

## Contributing and security

See [CONTRIBUTING.md](CONTRIBUTING.md) and the [Code of Conduct](CODE_OF_CONDUCT.md). Never attach real company
data to an issue or pull request; use a small synthetic example. Report security problems privately (see
[SECURITY.md](SECURITY.md)). [RELEASING.md](RELEASING.md) describes how a release is tagged, built, checked
and published.

## Licence

MIT, provided "as is" without warranty (see [LICENSE](LICENSE) and [docs/LIMITATIONS.md](docs/LIMITATIONS.md)).
All data in this repository is synthetic. The demo mine is on a local grid and represents no real operation.
