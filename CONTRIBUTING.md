# Contributing to MineGeo

Thank you for helping. MineGeo is maintained by one person in their own time, so small, focused changes are
easiest to review.

## Before you start

- For a bug, open an issue with the **Bug report** template. Include a small **synthetic** example that shows it.
- For a new feature, open an issue first so we can agree the approach before you write code.
- **Never attach real company data** to an issue or pull request: no drillhole, assay, production or survey
  data, database profiles or mappings, and no coordinates of a real operation. Make a small synthetic example
  instead (`minegeo.toolkit.demo_deposit()` is a good start). Issues and pull requests are public.

## Development set-up

```bat
git clone https://github.com/herawantomy/minegeo.git
cd minegeo
python -m pip install -e .[dev]
ruff check src tests
mypy --no-site-packages
pytest --cov=minegeo --cov-branch
```

The same checks run on every pull request (see `.github/workflows/ci.yml`). A pull request must pass all of them.

## Rules for code

- Follow the [data contract](docs/data_contract.md): grade columns are `<El>_<unit>` (`Au_gpt`, `Cu_pct`),
  lengths are in metres, dip is negative downwards, and every table declares its CRS.
- **A missing value is never zero.** Unknown grades stay `NaN`. A ratio with a zero or missing denominator is
  `NaN` with a status.
- Grades are always mass-weighted (or length-weighted down the hole), never simple averages.
- Problems in the data go to an issues table (`level`, `check`, `message`). Exceptions are only for calls that
  cannot run. See [docs/API.md](docs/API.md).
- Never modify an input. Write outputs only to the folder the user names.
- Read-only database access only: `SELECT` statements and `readonly=True` connections.
- Every new function has a docstring (Args / Returns / Raises) and tests. Numerical code needs a test against
  an independent result: a hand calculation, a textbook solution or a second implementation.
- Lines up to 120 characters; `ruff check` must pass.
- Changing a **Stable** function (see [docs/API.md](docs/API.md)) needs a deprecation period and a
  [CHANGELOG.md](CHANGELOG.md) entry with upgrade notes.

## Pull requests

- One topic per pull request, with a short description of what changed and why.
- Add a line under **Unreleased** in [CHANGELOG.md](CHANGELOG.md).
- Keep demo data synthetic. The Demo Mine is shared with GeoMinePlan and GeoOperate: if you change
  `examples/demo_mine/build_demo_mine.py`, rebuild the demo, update all three repositories and commit
  `data/` and `results/` together.

By contributing you agree that your contribution is licensed under the MIT licence of this project, and that
you have the right to contribute it (for example, it is not your employer's confidential work).

Everyone taking part follows the [Code of Conduct](CODE_OF_CONDUCT.md).
