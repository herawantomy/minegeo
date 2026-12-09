"""MineGeo local app: a small web service on this computer (127.0.0.1) serving the page and running recipes.

Nothing leaves the computer: no internet calls, no tracking. Each run gets its own folder under the runs folder
with the uploaded inputs, the settings (``run.json``), every output, ``issues.csv`` and ``log.txt``. A run is
written as ``<name>.partial`` and renamed when it finishes, so a half-written run is never mistaken for a result
(failed runs end in ``_failed``). The service stops by itself when no page has asked anything for
``idle_minutes``.
"""

from __future__ import annotations

import base64
import datetime as dt
import json
import os
import shutil
import threading
import time
import traceback
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import pandas as pd
import yaml

from minegeo import __version__
from minegeo.app.recipes import BY_ID, RECIPES, STAGES

DEFAULT_PORT = 8560
DEMO_FILES = {"collar": "demo_collar.csv", "survey": "demo_survey.csv", "assay": "demo_assay.csv",
              "qaqc_assays": "demo_qaqc_assays.csv", "qaqc_certificates": "demo_qaqc_certificates.csv"}
# the full demo mine: from the source folder (examples/demo_mine), or where the installer put it (MINEGEO_DEMO)
DEMO_MINE = next((p for p in (Path(__file__).resolve().parents[3] / "examples" / "demo_mine",
                              Path(os.environ.get("MINEGEO_DEMO", "")) if os.environ.get("MINEGEO_DEMO") else None)
                  if p is not None and (p / "data").exists()), Path("__no_demo_mine__"))
DEMO_MINE_FILES = {"collar": "data/resource_collar.csv", "survey": "data/resource_survey.csv",
                   "assay": "data/resource_assay.csv", "stockpile_template": "data/demo_stockpile.xlsx",
                   "recon_stages": "results/recon_stages.csv", "composites": "results/resource_composites.csv",
                   "blocks": "data/bm_resource.csv", "gc_blocks": "data/bm_gc.csv",
                   "surface_before": "data/op_survey_week0.csv", "surface_after": "data/op_survey_week1.csv",
                   "gc_composites": "results/gc_composites.csv", "recon_factors": "results/recon_factors.csv",
                   "stockpile_ledger": "results/stockpile_ledger.csv",
                   "met_balance_recovery": "results/met_balance_recovery.csv",
                   "ore_polygons": "data/ore_polygons.csv", "mill_template": "data/demo_mill_feed.xlsx"}
MAX_ISSUES_SHOWN = 300
# recipe inputs that a connected database can fill: demo key -> source table
SOURCE_TABLES = {"collar": "collar", "survey": "survey", "assay": "interval"}   # tables of the built-in layouts


def _write_template_table(df: pd.DataFrame, table: str, target: Path) -> None:
    """Write a database table as a filled template workbook (Data sheet, template type in the properties)."""
    from openpyxl import load_workbook

    from minegeo.production.template import SUBJECT_PREFIX
    from minegeo.toolkit.demo_db import TEMPLATE_TABLES

    df.to_excel(target, sheet_name="Data", index=False)
    if table in TEMPLATE_TABLES:
        wb = load_workbook(target)
        wb.properties.subject = SUBJECT_PREFIX + TEMPLATE_TABLES[table]
        wb.save(target)


def input_table(f) -> str | None:
    """The database table that fills a task input: named after the input's data key (``assay`` = ``interval``)."""
    from minegeo.toolkit.demo_db import INPUT_TABLE

    return INPUT_TABLE.get(f.demo, f.demo) if f.demo else None
SOURCE_KINDS = [{"id": "duckdb", "label": "DuckDB file"}, {"id": "sqlite", "label": "SQLite file"},
                {"id": "access", "label": "Microsoft Access file"},
                {"id": "odbc", "label": "ODBC data source (e.g. SQL Server)"},
                {"id": "file", "label": "Source file (.yaml, advanced)"}]


def default_runs_dir() -> Path:
    return Path.home() / "MineGeo" / "runs"


class App:
    """State of one running service: where runs go and when the last request came."""

    def __init__(self, runs_dir: str | Path | None = None):
        self.runs = Path(runs_dir) if runs_dir else default_runs_dir()
        self.runs.mkdir(parents=True, exist_ok=True)
        self.last_seen = time.time()
        self.source_settings = self.runs / "_database.json"
        self.source_recent = self.runs / "_database_recent.json"

    # --- database source ----------------------------------------------------------------------------------------
    def source_status(self) -> dict:
        """The connected database source (saved in the runs folder), or ``{"connected": False}``."""
        try:
            cfg = json.loads(self.source_settings.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"connected": False}
        return {"connected": True, **cfg}

    @property
    def layouts_dir(self) -> Path:
        """Your own table layouts: ``<home>/MineGeo/layouts`` (next to the runs folder)."""
        return self.runs.parent / "layouts"

    def layouts(self) -> list[dict]:
        """Table layouts for the picker: the built-in standard layout, then every .yaml in :attr:`layouts_dir`."""
        found = [("standard", resources.files("minegeo.app").joinpath("layouts/standard.yaml"))]
        if self.layouts_dir.is_dir():
            found += [(str(p), p) for p in sorted(self.layouts_dir.glob("*.yaml"))]
        out = []
        for lid, p in found:
            try:
                spec = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
            except (OSError, yaml.YAMLError):
                continue
            out.append({"id": lid, "name": str(spec.get("name") or Path(str(p)).stem),
                        "tables": sorted((spec.get("tables") or {}).keys()), "params": spec.get("params") or {}})
        return out

    def _layout_spec(self, layout: str) -> dict:
        if layout in ("", "standard"):
            text = resources.files("minegeo.app").joinpath("layouts/standard.yaml").read_text(encoding="utf-8")
        else:
            text = Path(layout).read_text(encoding="utf-8")
        return yaml.safe_load(text) or {}

    def source_options(self) -> dict:
        """What the database picker offers: kinds, table layouts, ODBC data sources and recent databases."""
        try:
            import pyodbc
            dsns = sorted(pyodbc.dataSources())
        except Exception:   # noqa: BLE001 - no pyodbc or no ODBC manager: just no list
            dsns = []
        try:
            recent = json.loads(self.source_recent.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            recent = []
        return {"kinds": SOURCE_KINDS, "layouts": self.layouts(), "layouts_folder": str(self.layouts_dir),
                "dsns": dsns, "recent": recent}

    def pick_file(self, kind: str) -> dict:
        """Open the Windows (or desktop) file dialog on this computer and return the chosen path."""
        types = {"duckdb": [("DuckDB database", "*.duckdb *.ddb *.db")],
                 "sqlite": [("SQLite database", "*.sqlite *.sqlite3 *.db")],
                 "access": [("Access database", "*.accdb *.mdb")],
                 "file": [("MineGeo source file", "*.yaml *.yml")]}.get(kind, [])
        try:
            import tkinter
            from tkinter import filedialog
            root = tkinter.Tk()
            root.withdraw()
            root.attributes("-topmost", True)
            path = filedialog.askopenfilename(parent=root, title="Choose the database",
                                              filetypes=[*types, ("All files", "*.*")])
            root.destroy()
        except Exception as exc:   # noqa: BLE001 - e.g. no desktop: the path can still be typed
            return {"ok": False, "error": f"The file dialog could not open ({exc}); type the path instead."}
        return {"ok": bool(path), "path": str(Path(path)) if path else ""}

    def connect_demo(self) -> dict:
        """Build the demo database (once per MineGeo version) and connect it."""
        from minegeo import __version__
        from minegeo.toolkit.demo_db import build_demo_database

        folder = self.runs.parent / "demo"
        stem = f"minegeo_demo_{__version__}"
        source = next((p for p in (folder / f"{stem}_source.yaml",) if p.exists()), None)
        if source is None:
            try:
                _, source = build_demo_database(folder / f"{stem}.duckdb",
                                                DEMO_MINE if (DEMO_MINE / "data").exists() else None)
            except Exception as exc:   # noqa: BLE001 - shown in plain words
                return {"ok": False, "error": f"The demo database could not be made ({type(exc).__name__}: {exc})"}
        return self.connect_source(str(source), demo=True)

    def connect_source(self, path: str = "", params: dict | None = None, kind: str = "", target: str = "",
                       layout: str = "standard", demo: bool = False) -> dict:
        """Connect a database and remember it for later runs.

        Either ``path`` (a source file) or ``kind`` + ``target`` (database file, or ODBC data source name /
        connection string) + ``layout`` (table layout). Every table is read once to check the connection.
        """
        from minegeo.database.source import load_source, read_source

        params = params or {}
        picked = None
        if kind and kind != "file":
            target = str(target or "").strip().strip('"')
            if not target:
                return {"ok": False, "error": "Please choose the database file (or ODBC data source)."}
            try:
                spec = self._layout_spec(layout)
            except (OSError, yaml.YAMLError) as exc:
                return {"ok": False, "error": f"The table layout could not be read: {exc}"}
            if kind == "odbc":
                conn = target if "=" in target else f"DSN={target}"
                spec["database"] = {"kind": "odbc", "connection": conn}
            else:
                spec["database"] = {"kind": kind, "path": str(Path(target).resolve())}
            label = Path(target).name if kind != "odbc" else target.split(";")[0]
            spec["name"] = f"{label} - {spec.get('name') or 'layout'}"
            path = str(self.runs / "_database_source.yaml")
            Path(path).write_text(yaml.safe_dump(spec, sort_keys=False, allow_unicode=True), encoding="utf-8")
            picked = {"kind": kind, "target": target, "layout": layout or "standard"}
        path = str(path or "").strip().strip('"')
        if not path:
            return {"ok": False, "error": "Please choose a database, or give the path of a source file (.yaml)."}
        try:
            src = load_source(path)
            given = {k: v for k, v in params.items() if str(v).strip() != ""}
            skipped: dict[str, str] = {}
            for t in list(src.tables):                   # a table that cannot be read is left out, with the reason
                try:
                    read_source(src, [t], params=given)
                except Exception as exc:   # noqa: BLE001 - the reason is shown on the Database card
                    skipped[t] = str(exc).splitlines()[0][:200]
            ok_tables = [t for t in src.tables if t not in skipped]
            if not ok_tables:
                first = next(iter(skipped.values()), "no tables")
                return {"ok": False, "error": f"Could not read any table of the database: {first}"}
            tables, issues = read_source(src, ok_tables, params=given)
        except FileNotFoundError:
            return {"ok": False, "error": f"File not found: {path}"}
        except (ValueError, KeyError) as exc:
            return {"ok": False, "error": f"Could not read the database: {exc}"}
        except Exception as exc:   # noqa: BLE001 - a driver error is shown in plain words
            return {"ok": False, "error": f"Could not open the database ({type(exc).__name__}: {exc})"}
        cfg = {"path": str(Path(path).resolve()), "name": src.name, "kind": src.kind, "describe": src.describe(),
               "params": {**src.params, **given}, "counts": {t: len(df) for t, df in tables.items()},
               "n_errors": int((issues["level"] == "error").sum()) if len(issues) else 0,
               "picked": picked, "demo": bool(demo), "tables": sorted(tables), "skipped": skipped,
               "results": src.results,
               "connected_at": dt.datetime.now().isoformat(timespec="seconds")}
        self.source_settings.write_text(json.dumps(cfg, indent=2, default=str), encoding="utf-8")
        if not demo:                                     # the demo is one button away; recent is for your own
            self._remember({"label": src.describe(), "path": None if picked else cfg["path"], **(picked or {}),
                            "params": cfg["params"]})
        return {"ok": True, **self.source_status()}

    def _remember(self, item: dict) -> None:
        try:
            recent = json.loads(self.source_recent.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            recent = []
        key = (item.get("path"), item.get("kind"), item.get("target"), item.get("layout"))
        recent = [item] + [r for r in recent if (r.get("path"), r.get("kind"), r.get("target"), r.get("layout"))
                           != key]
        self.source_recent.write_text(json.dumps(recent[:6], indent=2, default=str), encoding="utf-8")

    def _source_crs(self, source: dict) -> tuple[str, str | None]:
        """The coordinate system of the connected database's collars (one value), with a note for the result."""
        if "collar" not in (source.get("tables") or []):
            return "", None
        from minegeo.database.source import read_source
        try:
            collar = read_source(source["path"], ["collar"], source.get("params"))[0]["collar"]
        except Exception:   # noqa: BLE001 - then the task asks for it as usual
            return "", None
        values = sorted({str(v) for v in collar.get("crs", pd.Series(dtype=str)).dropna() if str(v).strip()})
        if len(values) != 1:
            return "", None
        return values[0], f"coordinate system {values[0]} taken from the database collars"

    def disconnect_source(self) -> dict:
        if self.source_settings.exists():
            self.source_settings.unlink()
        return {"ok": True, "connected": False}

    # --- runs ---------------------------------------------------------------------------------------------------
    def demo_file(self, key: str) -> Path | None:
        """Demo input for ``key``: from the demo mine when present, else from the small built-in demo deposit."""
        if key in DEMO_MINE_FILES and (DEMO_MINE / DEMO_MINE_FILES[key]).exists():
            return DEMO_MINE / DEMO_MINE_FILES[key]
        if key in DEMO_FILES:
            from minegeo.toolkit import write_demo

            folder = self.runs / "_demo_data"
            if not all((folder / f).exists() for f in DEMO_FILES.values()):
                write_demo(folder)
            return folder / DEMO_FILES[key]
        return None

    def run(self, recipe_id: str, params: dict, files: dict, use_demo: bool = False,
            from_run: str | None = None, use_source: bool = False) -> dict:
        """Run a recipe; ``files`` maps input name -> {"filename", "b64"}; ``from_run`` repeats a past run;
        ``use_source`` fills every empty input that has a table of the same name in the connected database."""
        if recipe_id not in BY_ID or BY_ID[recipe_id].run is None:
            return {"ok": False, "error": f"'{recipe_id}' is not available yet"}
        recipe = BY_ID[recipe_id]
        source = self.source_status() if (use_source or recipe_id == "db_read") else {"connected": False}
        if use_source and not source["connected"]:
            return {"ok": False, "error": "No database is connected. Connect one on the home page first."}
        db_tables: dict[str, pd.DataFrame] = {}
        if use_source:
            have = set(source.get("tables") or source.get("counts") or [])
            wanted = sorted({input_table(f) for f in recipe.files if input_table(f) in have
                             and not ((files or {}).get(f.name) or {}).get("b64")})
            if wanted:
                from minegeo.database.source import read_source
                try:
                    db_tables, _ = read_source(source["path"], wanted, source.get("params"))
                except Exception as exc:   # noqa: BLE001 - shown in plain words, nothing written yet
                    return {"ok": False, "error": f"Could not read the database: {exc}"}
        stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        name = f"{stamp}_{recipe_id}"
        n = 1
        while (self.runs / name).exists() or (self.runs / f"{name}.partial").exists():
            n += 1
            name = f"{stamp}_{recipe_id}_{n}"
        work = self.runs / f"{name}.partial"
        inputs = work / "inputs"
        inputs.mkdir(parents=True)
        paths: dict[str, Path | None] = {}
        from_dir = self.runs / from_run / "inputs" if from_run else None
        if from_run:
            old = json.loads((self.runs / from_run / "run.json").read_text(encoding="utf-8"))
            params = {**old.get("params", {}), **(params or {})}
        for f in recipe.files:
            paths[f.name] = None
            item = (files or {}).get(f.name)
            if item and item.get("b64"):
                target = inputs / f"{f.name}__{Path(item['filename']).name}"
                target.write_bytes(base64.b64decode(item["b64"]))
                paths[f.name] = target
            elif from_dir is not None:
                found = sorted(from_dir.glob(f"{f.name}__*"))
                if found:
                    paths[f.name] = Path(shutil.copy2(found[0], inputs / found[0].name))
            elif use_source and input_table(f) in db_tables:
                table = input_table(f)
                if f.accept == ".xlsx":                  # a filled template: the table goes on its Data sheet
                    target = inputs / f"{f.name}__database_{table}.xlsx"
                    _write_template_table(db_tables[table], table, target)
                else:
                    target = inputs / f"{f.name}__database_{table}.csv"
                    db_tables[table].to_csv(target, index=False)
                paths[f.name] = target
            elif use_demo and f.demo and self.demo_file(f.demo) is not None:
                src = self.demo_file(f.demo)
                paths[f.name] = Path(shutil.copy2(src, inputs / f"{f.name}__{src.name}"))
            if f.required and paths[f.name] is None:
                shutil.rmtree(work, ignore_errors=True)
                if use_demo and f.demo:
                    return {"ok": False, "error": (
                        f"The demo data for '{f.label}' is not installed. Choose your own file, or set the "
                        "MINEGEO_DEMO environment variable to the examples/demo_mine folder of the MineGeo "
                        "source (the offline installer does this for you).")}
                if use_source:
                    return {"ok": False, "error": f"The connected database has no table '{input_table(f)}' for "
                                                  f"'{f.label}': choose a file for it."}
                return {"ok": False, "error": f"Please choose a file for: {f.label}"}
        merged = {p.name: p.default for p in recipe.params}
        demo_mode = use_demo or (use_source and source.get("demo"))
        if demo_mode:
            merged.update(recipe.demo_params)
        # a field left empty on the page keeps the demo setting
        merged.update({k: v for k, v in (params or {}).items()
                       if v is not None and not (demo_mode and k in recipe.demo_params and str(v).strip() == "")})
        crs_note = None
        if use_source and "crs" in merged and not str(merged["crs"]).strip():
            merged["crs"], crs_note = self._source_crs(source)
        if recipe_id == "db_read" and not str(merged.get("source") or "").strip() and source["connected"]:
            merged["source"] = source["path"]
            if not str(merged.get("params") or "").strip():
                merged["params"] = ", ".join(f"{k}={v}" for k, v in (source.get("params") or {}).items())
        for p in recipe.params:
            if p.kind == "number":
                try:
                    merged[p.name] = float(merged[p.name])
                except (TypeError, ValueError):
                    shutil.rmtree(work, ignore_errors=True)
                    return {"ok": False, "error": f"'{p.label}' must be a number"}
            if p.kind == "check":
                merged[p.name] = merged[p.name] in (True, "true", "on", 1, "1")
        meta = {"run": name, "recipe": recipe_id, "title": recipe.title, "minegeo": __version__,
                "params": merged, "inputs": {k: (v.name if v else None) for k, v in paths.items()},
                "demo": use_demo, "repeat_of": from_run, "started": dt.datetime.now().isoformat(timespec="seconds"),
                "database": source.get("describe") if use_source else None}
        log = []
        try:
            res = recipe.run(paths, merged, work)
            status, summary, issues = "ok", res.summary, res.issues
            if crs_note:
                summary = [crs_note, *summary]
        except (ValueError, KeyError) as exc:
            status, summary, issues = "failed", [f"MineGeo could not run this: {exc}"], pd.DataFrame()
            log.append(traceback.format_exc())
        except Exception as exc:   # noqa: BLE001 - every failure is reported in plain words and logged in full
            status, summary = "failed", [f"Something went wrong ({type(exc).__name__}: {exc}). Details are in log.txt."]
            issues = pd.DataFrame()
            log.append(traceback.format_exc())
        issues = issues if isinstance(issues, pd.DataFrame) else pd.DataFrame()
        issues.to_csv(work / "issues.csv", index=False)
        meta.update(status=status, summary=summary, finished=dt.datetime.now().isoformat(timespec="seconds"),
                    n_issues=len(issues),
                    n_errors=int((issues["level"] == "error").sum()) if "level" in issues.columns else 0)
        (work / "log.txt").write_text("\n".join(summary + log) + "\n", encoding="utf-8")
        (work / "run.json").write_text(json.dumps(meta, indent=2, default=str), encoding="utf-8")
        final = self.runs / (name if status == "ok" else f"{name}_failed")
        work.rename(final)
        meta["run"] = final.name
        (final / "run.json").write_text(json.dumps(meta, indent=2, default=str), encoding="utf-8")
        meta["files"] = sorted(p.name for p in final.iterdir() if p.is_file() and p.name != "run.json")
        if status == "ok" and use_source and source.get("results"):
            meta["summary"] = meta["summary"] + [save_results(source["results"], final, meta,
                                                              (source.get("params") or {}).get("dataset"))]
        meta["issues"] = json.loads(issues.head(MAX_ISSUES_SHOWN).to_json(orient="records", default_handler=str)) \
            if len(issues) else []
        meta["ok"] = status == "ok"
        meta["folder"] = str(final)
        return meta

    def list_runs(self, limit: int = 30) -> list[dict]:
        out = []
        for d in sorted((p for p in self.runs.iterdir() if p.is_dir() and not p.name.startswith("_")
                         and not p.name.endswith(".partial")), reverse=True)[:limit]:
            try:
                meta = json.loads((d / "run.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            meta["files"] = sorted(p.name for p in d.iterdir() if p.is_file() and p.name != "run.json")
            out.append(meta)
        return out

    def file_path(self, run: str, name: str) -> Path | None:
        p = (self.runs / run / name).resolve()
        try:
            p.relative_to(self.runs.resolve())
        except ValueError:
            return None
        return p if p.is_file() else None


def save_results(db_path: str, folder: Path, meta: dict, dataset=None) -> str:
    """Append a run's CSV outputs to a results DuckDB: one table per task and file (``results.<task>__<file>``,
    with ``run`` and ``dataset`` columns) and one row in ``results.runs``. Never used for a source database that is
    not a DuckDB file."""
    import re

    try:
        import duckdb
    except ImportError:
        return "results not saved to the database: the duckdb package is not installed"
    path = Path(db_path)
    if path.suffix.lower() != ".duckdb":
        return "results not saved: the results database must be a .duckdb file"
    try:
        con = duckdb.connect(str(path))
    except Exception as exc:   # noqa: BLE001 - e.g. the file is open in another program
        return f"results not saved to the database ({type(exc).__name__}: {str(exc).splitlines()[0][:120]})"
    saved = []
    try:
        con.execute("CREATE SCHEMA IF NOT EXISTS results")
        for csv in sorted(folder.glob("*.csv")):
            if csv.name == "issues.csv" or csv.stat().st_size == 0:
                continue
            df = pd.read_csv(csv, low_memory=False)
            if df.empty:
                continue
            df.insert(0, "run", meta["run"])
            df.insert(1, "dataset", dataset)
            table = "results." + re.sub(r"[^A-Za-z0-9_]", "_", f"{meta['recipe']}__{csv.stem}").lower()
            con.register("_df", df)
            con.execute(f"CREATE TABLE IF NOT EXISTS {table} AS SELECT * FROM _df LIMIT 0")
            have = {r[0] for r in con.execute(f"DESCRIBE {table}").fetchall()}
            for col, typ, *_ in con.execute("DESCRIBE SELECT * FROM _df").fetchall():
                if col not in have:              # a later run with a new output column
                    con.execute(f'ALTER TABLE {table} ADD COLUMN "{col}" {typ}')
            con.execute(f"INSERT INTO {table} BY NAME SELECT * FROM _df")
            con.unregister("_df")
            saved.append(table.split(".", 1)[1])
        row = pd.DataFrame([{"run": meta["run"], "recipe": meta["recipe"], "title": meta.get("title"),
                             "status": meta.get("status"), "dataset": dataset, "started": meta.get("started"),
                             "finished": meta.get("finished"), "minegeo": meta.get("minegeo"),
                             "params": json.dumps(meta.get("params"), default=str), "folder": str(folder),
                             "tables": ", ".join(saved)}])
        con.register("_row", row)
        con.execute("CREATE TABLE IF NOT EXISTS results.runs AS SELECT * FROM _row LIMIT 0")
        con.execute("INSERT INTO results.runs BY NAME SELECT * FROM _row")
    except Exception as exc:   # noqa: BLE001 - the run itself is fine; only the copy failed
        return f"results not saved to the database ({type(exc).__name__}: {str(exc).splitlines()[0][:120]})"
    finally:
        con.close()
    return f"results also saved to {path.name}: {len(saved)} table(s) in schema results"


def _page() -> bytes:
    return resources.files("minegeo.app").joinpath("static/index.html").read_bytes()


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):          # quiet console
            pass

        def _send(self, body: bytes, ctype: str, status=HTTPStatus.OK, extra: dict | None = None):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, status=HTTPStatus.OK):
            self._send(json.dumps(obj, default=str).encode("utf-8"), "application/json", status)

        def do_GET(self):
            app.last_seen = time.time()
            u = urlparse(self.path)
            if u.path in ("/", "/index.html"):
                return self._send(_page(), "text/html; charset=utf-8")
            if u.path == "/api/ping":
                return self._json({"ok": True})
            if u.path == "/api/recipes":
                return self._json({"version": __version__, "runs_folder": str(app.runs),
                                   "stages": {k: {"title": t, "subtitle": s} for k, (t, s) in STAGES.items()},
                                   "recipes": [r.public() for r in RECIPES]})
            if u.path == "/api/runs":
                return self._json(app.list_runs())
            if u.path == "/api/source":
                return self._json(app.source_status())
            if u.path == "/api/source/options":
                return self._json(app.source_options())
            if u.path.startswith("/files/"):
                parts = [unquote(x) for x in u.path.split("/")[2:]]
                p = app.file_path(parts[0], "/".join(parts[1:])) if len(parts) >= 2 else None
                if p is None:
                    return self._json({"error": "file not found"}, HTTPStatus.NOT_FOUND)
                disp = "inline" if parse_qs(u.query).get("view") else "attachment"
                ctype = "text/csv" if p.suffix == ".csv" else (
                    "text/plain; charset=utf-8" if p.suffix in (".txt", ".md", ".json") else "application/octet-stream")
                return self._send(p.read_bytes(), ctype, extra={"Content-Disposition": f'{disp}; filename="{p.name}"'})
            return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)

        def do_POST(self):
            app.last_seen = time.time()
            u = urlparse(self.path)
            n = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                return self._json({"ok": False, "error": "the request could not be read"}, HTTPStatus.BAD_REQUEST)
            if u.path == "/api/run":
                return self._json(app.run(body.get("recipe", ""), body.get("params") or {}, body.get("files") or {},
                                          bool(body.get("use_demo")), body.get("repeat_of"),
                                          bool(body.get("use_source"))))
            if u.path == "/api/source":
                return self._json(app.connect_source(body.get("path", ""), body.get("params") or {},
                                                     body.get("kind", ""), body.get("target", ""),
                                                     body.get("layout", "standard")))
            if u.path == "/api/source/demo":
                return self._json(app.connect_demo())
            if u.path == "/api/source/pick":
                return self._json(app.pick_file(body.get("kind", "")))
            if u.path == "/api/source/clear":
                return self._json(app.disconnect_source())
            return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)

    return Handler


def serve(port: int = DEFAULT_PORT, runs_dir: str | Path | None = None, open_browser: bool = True,
          idle_minutes: float = 30.0) -> None:
    """Start the app and block until it is idle for ``idle_minutes`` (or Ctrl+C)."""
    app = App(runs_dir)
    httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(app))
    url = f"http://127.0.0.1:{httpd.server_address[1]}/"
    print(f"MineGeo {__version__} running at {url}  (runs folder: {app.runs})")
    print(f"It stops by itself {idle_minutes:g} minutes after the last page is closed. Ctrl+C stops it now.")

    def watchdog():
        while True:
            time.sleep(15)
            if time.time() - app.last_seen > idle_minutes * 60:
                httpd.shutdown()
                return

    threading.Thread(target=watchdog, daemon=True).start()
    if open_browser:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
