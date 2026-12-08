# Releasing MineGeo

A release is a git tag `vX.Y.Z` on a commit of `main` whose CI run is green. Pushing the tag runs
[.github/workflows/release.yml](.github/workflows/release.yml), which:

1. checks that the tag, the `version` in `pyproject.toml` and a `## X.Y.Z - YYYY-MM-DD` section of `CHANGELOG.md` agree;
2. builds the wheel and the source archive, runs `twine check`, installs the wheel in a fresh environment and
   runs the whole test suite and the validation cases against it;
3. creates the GitHub Release with the changelog section as notes, the wheel, the source archive and
   `SHA256SUMS.txt`; for a public repository it also adds a signed build-provenance attestation
   (`gh attestation verify <file> --repo herawantomy/minegeo` checks it);
4. publishes to PyPI with trusted publishing, only when the repository variable `PUBLISH_TO_PYPI` is `true`.

## Steps

1. Move the `Unreleased` entries of `CHANGELOG.md` under `## X.Y.Z - YYYY-MM-DD` and set the same version in
   `pyproject.toml` and `src/minegeo/__init__.py`.
2. `python validation/run_validation.py` (updates `docs/VALIDATION.md` with the new version), then
   `pytest` and `ruff check src tests validation tools`.
3. Commit, push, wait for CI to be green on every job.
4. `git tag -s vX.Y.Z -m "MineGeo X.Y.Z"` (signed tag; `-a` if no signing key) and `git push origin vX.Y.Z`.
5. Check the GitHub Release page and, for the offline installer, rebuild it with
   `python installer/build_installer.py` from the released wheel.

Version numbers follow [docs/API.md](docs/API.md#versions).

## One-time setup when the repository becomes public

- **Branch protection** for `main` (Settings → Rules → Rulesets): require a pull request, require the CI jobs
  `Lint and types`, `Secret scan (every commit)`, all six `Tests (...)` jobs and `Build and clean install
  (Windows)`; block force pushes and deletion. Optionally require signed commits.
- **Code security** (Settings → Code security): private vulnerability reporting (used by
  [SECURITY.md](SECURITY.md)), Dependabot alerts, secret scanning and push protection.
- **PyPI**: create the `minegeo` project on PyPI, add a trusted publisher for this repository, workflow
  `release.yml`, environment `pypi`; create the `pypi` environment in GitHub (Settings → Environments) with a
  required reviewer; then set the repository variable `PUBLISH_TO_PYPI` to `true`.
- **History**: `python tools/audit_history.py` must pass. It lists older file versions that hold UTM-sized
  coordinates as warnings; decide before going public whether to publish the history as it is or start the
  public repository from a single clean commit.
