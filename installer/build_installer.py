"""Build the MineGeo offline installer folder: everything a Windows PC needs, no internet and no admin rights.

The folder holds ``Setup_MineGeo.bat`` and ``files\\`` with a Python 3.13 installer, every wheel MineGeo needs
(including MineGeo itself) and the demo-mine data. The user copies the folder (or a zip of it) to a PC and runs
``Setup_MineGeo.bat`` once: it installs Python 3.13 for the current user if there is none, makes a private Python
environment in ``%USERPROFILE%\\MineGeo\\app`` (not AppData, which the Store Python redirects), installs the wheels from the folder only, copies the demo data and puts
a "MineGeo" shortcut on the desktop. Running it again updates MineGeo; past runs and settings are kept.

Build (on a PC with internet only if wheels are missing):

    python installer/build_installer.py --python-exe <python-3.13.x-amd64.exe> --wheels <folder with wheels>
           [--wheels <another folder>] [--download-missing] --out dist

``--download-missing`` lets pip fetch wheels that the given folders do not have from PyPI; without it the build
stops and lists them.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent


EXTRAS = "db,duckdb"


def _version() -> str:
    for line in (REPO / "pyproject.toml").read_text(encoding="utf-8").splitlines():
        if line.strip().startswith("version"):
            return line.split("=", 1)[1].strip().strip('"')
    raise SystemExit("version not found in pyproject.toml")


def _pip(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "pip", *args], capture_output=True, text=True)


def build(python_exe: Path, wheel_dirs: list[Path], out: Path, download_missing: bool) -> Path:
    version = _version()
    target = out / f"MineGeo_{version}_offline"
    if target.exists():
        shutil.rmtree(target)
    files = target / "files"
    wheels = files / "wheels"
    wheels.mkdir(parents=True)

    print(f"1/4 MineGeo {version} wheel")
    r = _pip("wheel", str(REPO), "--no-deps", "--no-build-isolation", "-w", str(wheels))
    if r.returncode:
        raise SystemExit(f"building the MineGeo wheel failed:\n{r.stdout}\n{r.stderr}")
    own = next(wheels.glob("minegeo-*.whl"))

    print("2/4 dependency wheels for Windows 64-bit, Python 3.13")
    # with the database extras: duckdb (DuckDB files) and pyodbc (Access and ODBC databases)
    base = ["download", f"minegeo[{EXTRAS}]=={version}", "-d", str(wheels), "--only-binary=:all:",
            "--platform", "win_amd64", "--python-version", "3.13", "--implementation", "cp"]
    links = [a for d in [wheels, *wheel_dirs] for a in ("--find-links", str(d))]
    r = _pip(*base, "--no-index", *links)
    if r.returncode:
        if not download_missing:
            raise SystemExit("some wheels are not in the given folders (pip says):\n" + r.stderr.strip().splitlines()[-1]
                             + "\nAdd a folder that has them, or rerun with --download-missing (needs internet).")
        print("    fetching the missing wheels from PyPI ...")
        r = _pip(*base, *links)
        if r.returncode:
            raise SystemExit(f"downloading wheels failed:\n{r.stderr}")

    print("3/4 Python installer, setup scripts and demo data")
    if not python_exe.exists():
        raise SystemExit(f"Python installer not found: {python_exe}")
    shutil.copy2(python_exe, files / python_exe.name)
    for name in ("Setup_MineGeo.bat",):
        shutil.copy2(HERE / name, target / name)
    for name in ("find_python.cmd", "make_shortcut.ps1"):
        shutil.copy2(HERE / name, files / name)
    demo = REPO / "examples" / "demo_mine"
    for sub in ("data", "results"):
        if (demo / sub).exists():
            shutil.copytree(demo / sub, files / "demo_mine" / sub)
    (target / "READ_ME.txt").write_text(
        f"MineGeo {version} - offline installer\n\n"
        "1. Copy this whole folder to the PC (or open it from the network drive).\n"
        "2. Double-click Setup_MineGeo.bat. No internet and no administrator rights are needed.\n"
        "3. Start MineGeo from the 'MineGeo' shortcut on the desktop. It opens in the browser.\n\n"
        "Running the setup again updates MineGeo. Your runs are kept in <home>\\MineGeo\\runs.\n", encoding="utf-8")

    print("4/4 contents")
    n = len(list(wheels.glob("*.whl")))
    size = sum(p.stat().st_size for p in target.rglob("*") if p.is_file()) / 1e6
    print(f"    {n} wheels, {size:.0f} MB -> {target}")
    return target


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--python-exe", required=True, type=Path, help="python-3.13.x-amd64.exe")
    ap.add_argument("--wheels", action="append", type=Path, default=[], help="folder with wheels (repeat)")
    ap.add_argument("--download-missing", action="store_true")
    ap.add_argument("--out", type=Path, default=REPO / "dist")
    a = ap.parse_args(argv)
    build(a.python_exe, a.wheels, a.out, a.download_missing)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
