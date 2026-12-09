# MineGeo Python API: stability, errors, outputs and parameters

This page says which functions you can build on, what they return, how they fail and which parameter values are
sensible. [EXAMPLES.md](EXAMPLES.md) has a runnable example for every Stable function, and the generated HTML
reference of every public function and docstring is built by CI (see "API reference" below). The command line (`minegeo --help`) and the app use the same functions.

## Versions

MineGeo follows [semantic versioning](https://semver.org) (`MAJOR.MINOR.PATCH`) from 1.0.0:

- **PATCH** (1.0.0 → 1.0.1): bug fixes, new checks, new issue codes and new optional arguments only.
  Existing calls keep working and return the same columns.
- **MINOR** (1.0 → 1.1): new functions and features. It may change a **Beta** or **Experimental** function, never
  a **Stable** one.
- **MAJOR** (1.x → 2.0): the only release that may change or remove a **Stable** function, and only after at
  least one minor release that warns with a `DeprecationWarning`. [CHANGELOG.md](../CHANGELOG.md) says what to
  change.
- A new issue `check` code, or a new column added at the end of an output table, is not a breaking change.
  Read issue tables by `level` and `check`, and read output columns by name, never by position.

## Stability

| Level | Meaning | Modules and functions |
|---|---|---|
| **Stable** | Signature, output columns and issue codes are kept (see Versions). Covered by reference tests. | `core.contract` (`validate`, `grade_columns`, `fields`), `core.units`, `core.drillhole` (`stations`, `locate`, `add_xyz`), `blockmodel` (`composite`, `length_check`, `make_grid`, `idw`, `kriging`, `parse_variogram`, `Variogram`), `reconciliation` (`reconcile`, `summarise_stages`, `waterfall`, `factor_values`), `qaqc` (`run_qaqc`, `check_crm`, `check_blanks`, `check_duplicates`), `database` (`build_profile`, `profile_from_catalog`, `check_table`, `check_file`, `export_table`, `export_file`, `load_mapping`), `production` (`check_table`, `read_template`, `write_template`, `metallurgical_balance`) |
| **Beta** | Works and is tested; arguments or output columns may still change in a minor release. | `gradecontrol` (`classify`, `class_summary`, `metal_equivalent`, `equivalent_factors`, `ore_probability`, `classify_probability`, `slider_data`), `digmap` (`propose_polygons`, `polygon_tonnes`, `approve`), `survey` (`read_surface`, `deplete_fraction`, `deplete_between_surfaces`, `deplete_drive`), `production` model (`start_model`, `update`, `mined_summary`, `save_version`), `stockpile.run_ledger`, `reconciliation.reconcile_period`, `blockmodel` variogram fitting (`experimental`, `fit_spherical`, `directional_model`), `reporting.report_pack`, database sources (`load_source`, `source_from_dict`, `read_source`, `check_select`, `write_source_tables`; see [database_sources.md](database_sources.md)) |
| **Experimental** | May change or be removed in any release. | `core.wireframe` (`.tridb` and Surpac binary `.str`/`.dtm` readers, `load_wireframes`, `inside_any`), the app's HTTP API (`/api/...`, `App`, recipes), `toolkit.demo` and `toolkit.demo_db` (demo data only, their numbers change when the demo is improved) |

Anything not listed, or starting with `_`, is internal.

## How MineGeo reports problems

MineGeo separates three kinds of problem:

1. **Problems in the data**, such as an overlapping interval, an unknown hole, a CRM out of limits or a missing
   grade. These come back as rows of an **issues table** and are never raised as exceptions, so one bad row
   never stops a run. Issues tables have `level` (`error`, `warning` or `info`), `check` (a fixed code, listed
   below) and `message` (plain text, may be reworded). Rows with an `error` are **held**: they are left out of
   the ready / import output and kept in a `held` table.
2. **Calls that cannot run**, such as a missing key column, an unknown unit, a negative length or a variogram
   that can't be read. These raise **`ValueError`** with a message naming the column or value.
3. **Unknown names**, such as a table, profile table or grade column that does not exist. These raise
   **`KeyError`**, or `ValueError` where the docstring says so.

A missing value is never read as zero. A grade that is unknown stays `NaN`. A factor whose denominator is zero or
missing is `NaN`, with a `status` explaining why.

### Issue codes

| Function | `check` codes |
|---|---|
| `validate` | `missing_column`, `missing_value`, `not_number`, `out_of_range`, `duplicate_hole`, `mixed_crs`, `unknown_hole`, `beyond_end_of_hole`, `duplicate_survey`, `from_not_below_to`, `overlap`, `gap`, `collar_unusable` |
| `composite` | `bad_interval`, `overlap`, `low_coverage` |
| `add_xyz` / `stations` | `no_survey`, `collar_orientation`, `survey_without_collar`, `unknown_hole` (coordinates stay `NaN`) |
| `database.check_table` | `missing_required_column`, `unknown_column`, `column_not_supplied`, `required_empty`, `not_numeric`, `not_date`, `not_bit`, `too_long`, `unknown_code`, `lookup_not_verified`, `duplicate_key` |
| `qaqc.run_qaqc` | statuses `pass`, `warning`, `fail`, `not judged` per CRM, blank, duplicate and batch |

### Command-line exit codes

| Code | Meaning |
|---|---|
| 0 | Done, nothing held |
| 2 | Wrong command-line arguments (usage error) |
| 3 | Done, but rows were held or the data has errors (`validate`, `db-export`, `prod-check`); or a `ValueError` / `KeyError` |
| 4 | Any other failure, e.g. a file that can't be read (message on stderr) |

## Guarantees

### Numerical precision

- All calculations use 64-bit floating point (`float64`). MineGeo does not round results; round only for display
  or reporting.
- Exact methods agree with independent references to rounding error. Minimum-curvature desurvey, compositing,
  kriging, inverse distance, variograms and reconciliation all agree to better than 1e-6 (relative or in metres).
  Approximate methods have a stated discretisation error: partial-block depletion depends on `subdivisions`, and
  minimum curvature is approximate between readings for holes that are not circular arcs. The cases, tolerances
  and results are in [VALIDATION.md](VALIDATION.md).
- Results are deterministic: the same inputs and arguments give the same output on every run and platform, to
  rounding. Functions that thin or sample data (`experimental` with more than 4,000 composites) take a `seed`.

### Coordinates (CRS)

- Coordinates are used exactly as given, in metres, in one projected or local grid. MineGeo never reprojects,
  never guesses a CRS and never mixes grids.
- `validate` reports a table with more than one value in its `crs` column as a `mixed_crs` error. Collar, survey,
  block model and surfaces must already be in the same grid; MineGeo cannot check tables that carry no `crs`
  column against each other.
- Azimuths are from grid north of that grid, clockwise, in degrees; dips are negative downwards; elevations are
  `z` up.

### Missing data

- A missing value (`NaN`, empty cell) stays missing. It is never read as zero and never silently dropped.
- A grade that cannot be estimated (too few samples, no samples in the domain) stays `NaN`, with `n_samples`
  showing why.
- A composite grade is left missing when less than `min_coverage` of the composite length carries that grade;
  composites also report `coverage` (sampled length / composite length). Stage summaries report, per grade,
  the tonnes carrying a grade and their share (`<grade>_known_t`, `<grade>_coverage`), so a result built on
  partial data can be seen.
- A factor or recovery whose denominator is zero or missing is `NaN`, with a `status` saying which input was
  missing.

### Failures

- Data problems never raise. They come back as rows of an issues table (see above), and the call returns
  everything it could compute.
- A call that cannot run raises `ValueError` (or `KeyError` for an unknown name); it does not return partial
  results.
- Functions do not change the tables passed to them; they return new tables. Functions that write files write
  only to the paths or folder given, and never overwrite the input.

## Main output tables

| Function | Returns |
|---|---|
| `validate(df, table, collar)` | issues: `row, column, value, level, check, message` (`row` is the 0-based position) |
| `composite(...)` | `(composites, issues)`: `hole_id, from_m, to_m, length, [domain], n_samples, coverage`, then one column per grade |
| `add_xyz(...)` | `(intervals + x, y, z [and x_from ... z_to], issues)` |
| `kriging(...)` / `idw(...)` | the blocks with each grade, `n_samples`, `kv` (kriging variance), `slope` (slope of regression, first grade), `est_method` |
| `ore_probability(...)` | the blocks with `P_<cutoff>` (probability) and `proportion_<cutoff>` (domain share of ore) per cut-off |
| `reconcile(...)` | one row per period (and `ALL`) × factor × grade: stages, tonnes, grades, metals, `tonnage_factor, grade_factor, metal_factor, coverage, status` |
| `waterfall(...)` | per stage step: `metal_from, metal_to, tonnage_effect, grade_effect, metal_change, status` |
| `run_qaqc(...)` | `QAQCResult` with `crm, blanks, duplicates, batches` tables |
| `export_table(...)` | `(database rows, CheckResult with ready, held, issues)` |

## Recommended parameter ranges

These are starting points. Every mine should confirm them on its own data, and the app forms use the same
defaults.

| Parameter | Default | Usual range | Notes |
|---|---|---|---|
| Composite `length` | none | 1–2 × the most common sample length; ≤ ½ the block height | GC: often the bench height or half of it |
| `min_coverage` | 0.5 | 0.5–0.8 | Share of a composite that must carry a grade |
| `residual` | `equal` | `equal` | `keep` / `drop` only to match an older model |
| Block size | none | ¼–½ of the drill spacing (resource); ≥ the selective mining unit (GC) | Smaller blocks don't add information |
| Kriging `search_factor` | 1.0 | 1.0–2.0 | Search radius = variogram ranges × this factor |
| `min_samples` / `max_samples` | 4 / 16 (IDW 2 / 16) | 3–8 / 12–32 | With fewer than `min_samples`, the block stays unestimated |
| `discretisation` | 2×2×2 | 2×2×2 to 4×4×2 | Points per block for block kriging |
| Variogram `nugget` share | none | 0.1–0.5 of the sill | Gold veins are often 0.3–0.5 |
| Variogram ranges | none | 1–3 × the drill spacing along strike | Minor range ≥ composite length |
| Ore probability `required` | 0.7 (app) | 0.5–0.8 | Higher means less dilution but more ore left in the uncertain class |
| Indicator `nugget_fraction` | 0.2 | 0.1–0.4 | |
| Digmap `min_width` | none | the smallest width the equipment digs | |
| CRM limits | ±2 SD warning, ±3 SD fail | as certified | Two results beyond 2 SD on the same side in one batch also fail |
| Duplicate HARD limit | caller sets | field 20–30 %, coarse reject 10–20 %, pulp ≤ 10 % | Set `min_mean` to about 10 × the detection limit |
| Metallurgical balance `tolerance` | 5 % | 2–5 % | |

## Reconciliation

The factor definitions and default acceptance limits are in [reconciliation.md](reconciliation.md).

## API reference

CI builds an HTML reference of every public module, function and docstring with
[pdoc](https://pdoc.dev) on every push. Download it as the `api-reference` artifact of the CI run, or build it
locally:

```
pip install pdoc
pdoc minegeo -o api-reference
```
