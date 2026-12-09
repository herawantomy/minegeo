"""Recipes shown in the MineGeo app: one form per task, grouped by workflow stage.

A recipe declares the files it needs, its settings, the demo data it can run on, and a ``run`` function that writes
its outputs into the run folder and returns a short summary and the issues found. Recipes that are planned but not
built yet are listed with the release they arrive in, so the home screen shows the whole workflow.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

STAGES = {
    "A": ("Data", "Import, check and desurvey drillhole data"),
    "B": ("Geology and grade", "Composite, domain and estimate"),
    "C": ("Mining decisions", "Ore maps and blast tonnes"),
    "D": ("Production", "Templates, stockpiles and plant"),
    "E": ("Reconcile and report", "F1 / F2 / F3 and report packs"),
}


@dataclass(frozen=True)
class FileInput:
    name: str
    label: str
    required: bool = True
    accept: str = ".csv"
    demo: str | None = None          # demo file key: collar, survey, assay


@dataclass(frozen=True)
class Param:
    name: str
    label: str
    kind: str = "text"               # text, number, choice, check
    default: object = ""
    choices: tuple = ()
    help: str = ""


@dataclass
class RunResult:
    summary: list[str]
    issues: pd.DataFrame = field(default_factory=pd.DataFrame)


@dataclass(frozen=True)
class Recipe:
    id: str
    stage: str
    title: str
    description: str
    files: tuple[FileInput, ...] = ()
    params: tuple[Param, ...] = ()
    run: Callable | None = None
    planned: str = ""                # release, for recipes not built yet
    demo_params: dict = field(default_factory=dict)

    def public(self) -> dict:
        return {"id": self.id, "stage": self.stage, "title": self.title, "description": self.description,
                "planned": self.planned, "has_demo": any(f.demo for f in self.files) or self.id == "prod_template",
                "has_db": any(f.demo for f in self.files),
                "files": [f.__dict__ for f in self.files],
                "params": [{**p.__dict__, "choices": list(p.choices)} for p in self.params]}


def _csv(path: Path | None) -> pd.DataFrame | None:
    return pd.read_csv(path) if path else None


SAME_UNIT = {"gpt": "ppm", "ppm": "gpt"}          # g/t and ppm are the same grade unit


def _grade_in(columns, name: str) -> str | None:
    """The column holding grade ``name``: the name itself, or the same element in the twin unit (Au_gpt = Au_ppm)."""
    cols = list(columns)
    if name in cols:
        return name
    el, _, unit = str(name).rpartition("_")
    twin = f"{el}_{SAME_UNIT[unit.lower()]}" if el and unit.lower() in SAME_UNIT else None
    return twin if twin in cols else None


def _grades_text(columns) -> str:
    from minegeo.core.contract import grade_columns

    found = list(grade_columns(columns))
    return ", ".join(found) if found else "none"


def _grade_or_fail(columns, name: str, what: str, notes: list[str]) -> str:
    """Resolve one grade name, noting a ppm / g/t swap; ValueError listing the grade columns when it is missing."""
    col = _grade_in(columns, name)
    if col is None:
        raise ValueError(f"the {what} have no grade column {name!r}; their grade columns are: {_grades_text(columns)}")
    if col != name:
        notes.append(f"{name} read as {col} (ppm = g/t)")
    return col


def _map_grades(d: dict, columns, notes: list[str]) -> dict:
    """Keys of ``d`` turned into the file's column names where a ppm / g/t twin exists; others are kept as given."""
    out = {}
    for k, v in d.items():
        col = _grade_in(columns, k)
        if col and col != k:
            notes.append(f"{k} read as {col} (ppm = g/t)")
        out[col or k] = v
    return out


def _rule_for(rule: str, columns, notes: list[str]) -> str:
    """An ore rule (``Au_gpt >= 1``) with each g/t or ppm grade turned into the twin column the file has."""
    return re.sub(r"\b[A-Za-z]{1,3}_(?:gpt|ppm)\b",
                  lambda m: _map_grades({m.group(0): 0}, columns, notes).popitem()[0], str(rule))


def _pairs(text: str, sep: str = "=") -> dict[str, str]:
    out = {}
    for item in str(text).replace(";", ",").split(","):
        item = item.strip()
        if not item:
            continue
        if sep not in item:
            raise ValueError(f"'{item}' should look like NAME{sep}VALUE")
        k, v = item.split(sep, 1)
        out[k.strip()] = v.strip()
    return out


# --- run functions -------------------------------------------------------------------------------------------------

def run_validate(files, p, out: Path) -> RunResult:
    from minegeo.core.contract import validate

    df = _csv(files["data"])
    issues = validate(df, p["table"], _csv(files.get("collar")))
    n_err = int((issues.level == "error").sum()) if len(issues) else 0
    return RunResult([f"{len(df)} rows checked against the {p['table']} table of the data contract",
                      f"{n_err} errors, {len(issues) - n_err} warnings / notes"], issues)


def run_db_read(files, p, out: Path) -> RunResult:
    from minegeo.database.source import read_source, write_source_tables

    if not str(p.get("source") or "").strip():
        raise ValueError("connect a database on the home page, or give the path of a source file (.yaml)")
    values = _pairs(p.get("params") or "") if str(p.get("params") or "").strip() else None
    tables, issues = read_source(str(p["source"]).strip().strip('"'), params=values)
    write_source_tables(tables, issues, out)
    n_err = int((issues.level == "error").sum()) if len(issues) else 0
    lines = [f"{t}: {len(df)} rows -> {t}.csv" for t, df in tables.items()]
    lines.append(f"Checked against the data contract: {n_err} errors, {len(issues) - n_err} warnings / notes")
    return RunResult(lines, issues)


def run_desurvey(files, p, out: Path) -> RunResult:
    from minegeo.core.drillhole import add_xyz, stations

    collar, survey = _csv(files["collar"]), _csv(files["survey"])
    st, issues = stations(collar, survey)
    st.to_csv(out / "hole_traces.csv", index=False)
    lines = [f"{collar.hole_id.nunique()} holes desurveyed (minimum curvature) -> hole_traces.csv"]
    if files.get("intervals"):
        iv, issues = add_xyz(_csv(files["intervals"]), collar, survey, ends=bool(p.get("ends")))
        iv.to_csv(out / "intervals_xyz.csv", index=False)
        lines.append(f"{len(iv)} intervals with mid-point coordinates -> intervals_xyz.csv")
    return RunResult(lines, issues)


def _top_cut(comps: pd.DataFrame, text: str, lines: list[str]) -> pd.DataFrame:
    """Cap grades at their top-cut (``Au_ppm=10, Cu_pct=5``); the uncapped value is kept as ``<grade>_uncut``."""
    if not str(text or "").strip():
        return comps
    swaps: list[str] = []
    caps = _map_grades({k: float(v) for k, v in _pairs(text).items()}, comps.columns, swaps)
    lines.extend(dict.fromkeys(swaps))
    for g, cap in caps.items():
        if g not in comps.columns:
            raise ValueError(f"top-cut grade {g!r} is not a column; grade columns are: {_grades_text(comps.columns)}")
        n = int((comps[g] > cap).sum())
        comps[f"{g}_uncut"] = comps[g]
        comps[g] = comps[g].clip(upper=cap)
        lines.append(f"top-cut {g} at {cap:g}: {n} composites capped")
    return comps


def _pick_grades(columns, text: str) -> list[str] | None:
    """Grade columns for a list of elements or columns (``Au, Cu`` or ``Au_ppm``); None = every grade."""
    from minegeo.core.contract import grade_columns

    if not str(text or "").strip():
        return None
    have = list(grade_columns(columns))
    out: list[str] = []
    for item in [t.strip() for t in str(text).replace(";", ",").split(",") if t.strip()]:
        if item in have:
            out.append(item)
            continue
        cols = [c for c in have if c.split("_")[0].lower() == item.split("_")[0].lower()]
        cols.sort(key=lambda c: ["gpt", "ppm", "pct", "ppb"].index(c.split("_")[-1])
                  if c.split("_")[-1] in ("gpt", "ppm", "pct", "ppb") else 9)
        if cols:
            out.append(cols[0])
    if not out:
        raise ValueError(f"none of {text!r} is a grade column; grade columns are: {_grades_text(columns)}")
    return list(dict.fromkeys(out))


def _wireframe_domain(spec: str, name: str, comps: pd.DataFrame, blocks: pd.DataFrame,
                      lines: list[str]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Keep only composites and blocks inside the wireframes (block centres), domain = ``name``."""
    from minegeo.core.wireframe import inside_any, load_wireframes

    meshes = load_wireframes(spec)
    ci = inside_any(meshes, comps[["x", "y", "z"]].to_numpy(float))
    bi = inside_any(meshes, blocks[["x", "y", "z"]].to_numpy(float))
    lines.append(f"wireframes: {len(meshes)} solids; {int(ci.sum())} of {len(comps)} composites and {int(bi.sum())} "
                 f"of {len(blocks)} blocks inside (domain {name})")
    if not ci.any():
        raise ValueError("no composite lies inside the wireframes - check the files and the coordinate system")
    return comps[ci].assign(domain=name), blocks[bi].assign(domain=name).reset_index(drop=True)


def run_composite(files, p, out: Path) -> RunResult:
    from minegeo.blockmodel import composite
    from minegeo.core.drillhole import add_xyz

    iv = _csv(files["intervals"])
    comps, issues = composite(iv, float(p["length"]), by_domain=bool(p.get("by_domain", True)),
                              residual=p["residual"], min_coverage=float(p["min_coverage"]))
    lines = [f"{len(iv)} intervals -> {len(comps)} composites of about {float(p['length']):g} m ({p['residual']})"]
    if files.get("collar") and files.get("survey"):
        comps, ds = add_xyz(comps, _csv(files["collar"]), _csv(files["survey"]))
        issues = pd.concat([issues, ds], ignore_index=True)
        lines.append("mid-point coordinates added from collar and survey")
    comps = _top_cut(comps, p.get("top_cut", ""), lines)
    comps.to_csv(out / "composites.csv", index=False)
    lines.append("-> composites.csv")
    return RunResult(lines, issues)


def run_prod_template(files, p, out: Path) -> RunResult:
    from minegeo.production import TABLES, write_template

    elements = [(k, v) for k, v in _pairs(p.get("elements", "")).items()] or None
    tables = sorted(TABLES) if p["table"] == "all" else [p["table"]]
    names = []
    for t in tables:
        kw = {"elements": elements} if elements else {}
        names.append(write_template(t, out / f"minegeo_{t}_template.xlsx", **kw).name)
    return RunResult([f"{len(names)} template(s) written: " + ", ".join(names)])


def run_prod_check(files, p, out: Path) -> RunResult:
    from minegeo.production import metallurgical_balance, read_template
    from minegeo.stockpile import run_ledger

    chk = read_template(files["filled"], sheet=p.get("sheet") or "Data")
    chk.ready.to_csv(out / f"{chk.table}_ready.csv", index=False)
    chk.held.to_csv(out / f"{chk.table}_held.csv", index=False)
    lines = [f"{chk.table}: {len(chk.data)} rows, {len(chk.ready)} ready, {len(chk.held)} held"]
    issues = chk.issues
    if chk.table == "stockpile" and len(chk.ready):
        led, more = run_ledger(chk.ready)
        led.to_csv(out / "stockpile_ledger.csv", index=False)
        issues = pd.concat([issues, more], ignore_index=True)
        lines.append("stockpile ledger -> stockpile_ledger.csv")
    if chk.table == "met_balance" and len(chk.ready):
        bal, more = metallurgical_balance(chk.ready, float(p.get("tolerance", 5)))
        bal.to_csv(out / "met_balance_recovery.csv", index=False)
        issues = pd.concat([issues, more], ignore_index=True)
        lines.append("recoveries and balance -> met_balance_recovery.csv")
    return RunResult(lines, issues)


def run_db_check(files, p, out: Path) -> RunResult:
    from minegeo.database import check_file, load_profile

    paths = check_file(files["data"], load_profile(files["profile"]), p["table"], out)
    issues = pd.read_csv(paths["issues"])
    ready, held = len(pd.read_csv(paths["ready"])), len(pd.read_csv(paths["held"]))
    return RunResult([f"{ready} rows ready to import, {held} held", f"import the file {paths['ready'].name}"], issues)


def run_db_export(files, p, out: Path) -> RunResult:
    from minegeo.database import export_file

    res = export_file(files["data"], files["mapping"], out, profile_path=files.get("profile"),
                      constants=_pairs(p.get("constants", "")) or None)
    lines = [f"{res['rows']} rows mapped to {res['table']} -> {res['export'].name}"]
    issues = pd.DataFrame()
    if "n_ready" in res:
        lines.append(f"{res['n_ready']} ready to import ({res['ready'].name}), {res['n_held']} held")
        issues = pd.read_csv(res["issues"])
    else:
        lines.append("no profile given, so the rows were not checked")
    return RunResult(lines, issues)


def run_qaqc_task(files, p, out: Path) -> RunResult:
    from minegeo.qaqc import run_qaqc

    assays = _csv(files["assays"])
    certs = _csv(files.get("certificates")) if files.get("certificates") else None
    blank = {k: float(v) for k, v in _pairs(p["blank_limits"]).items()}
    dups = {k: float(v) for k, v in _pairs(p["duplicate_limits"]).items()}
    mins = {k: float(v) for k, v in _pairs(p.get("min_mean", "")).items()}
    from minegeo.core.contract import grade_columns

    swaps: list[str] = []
    blank = _map_grades(blank, assays.columns, swaps)
    mins = _map_grades(mins, assays.columns, swaps)
    have = list(grade_columns(assays.columns))
    judged = []
    for el in [e.strip() for e in str(p.get("elements") or "").replace(";", ",").split(",") if e.strip()]:
        cols = [c for c in have if c.split("_")[0].lower() == el.split("_")[0].lower()]
        cols.sort(key=lambda c: ["gpt", "ppm", "pct", "ppb"].index(c.split("_")[-1])
                  if c.split("_")[-1] in ("gpt", "ppm", "pct", "ppb") else 9)
        if cols:
            judged.append(cols[0])
    if str(p.get("elements") or "").strip() and not judged:
        raise ValueError(f"none of the elements {p['elements']!r} is a grade column of the assay file; its grade "
                         f"columns are: {_grades_text(assays.columns)}")
    res = run_qaqc(assays, certs, crm_codes=p["crm_codes"], blank_codes=p["blank_codes"], duplicate_limits=dups,
                   blank_limits=blank, min_mean=mins, grades=judged or None,
                   crm_pass_pct=float(p["crm_pass_pct"]), crm_fail_pct=float(p["crm_fail_pct"]),
                   crm_warn_sd=float(p["crm_warn_sd"]), crm_fail_sd=float(p["crm_fail_sd"]),
                   batch_crm_fails=int(float(p["batch_crm_fails"])), warnings_pass=bool(p.get("warnings_pass")))
    for name in ("crm", "blanks", "duplicates", "batches", "crm_summary", "duplicate_summary"):
        getattr(res, name).to_csv(out / f"qaqc_{name}.csv", index=False)
    b = res.batches
    lines = [f"{len(b)} batches: " + ", ".join(f"{int((b['status'] == s).sum())} {s}"
                                              for s in ("pass", "warning", "check", "fail", "not judged"))]
    if judged:
        lines.insert(0, "judged: " + ", ".join(judged))
    lines[0:0] = list(dict.fromkeys(swaps))
    left_out = int(sum((getattr(res, n)["status"] == "not judged").sum() for n in ("crm", "blanks", "duplicates")))
    if left_out:
        lines.append(f"{left_out} QC results could not be judged (no reference value, no result, original not "
                     "found or no batch) and are left out of pass / fail; see the note column")
    for _, r in b[b["status"].isin(["warning", "check", "fail"])].iterrows():
        lines.append(f"  {r['batch']}: {r['status']} (CRM fail {r['crm_fail']}, CRM warning {r['crm_warning']}, "
                     f"blank fail {r['blank_fail']})")
    if certs is None:
        lines.append("no CRM certificate file given, so CRMs were not checked")
    for _, r in res.duplicate_summary.iterrows():
        lines.append(f"duplicates {r['type']} {r['grade']}: {r['within_limit_pct']:.0f} % of {int(r['pairs'])} pairs "
                     f"within {r['limit_pct']:g} % HARD")
    lines.append("-> qaqc_batches.csv, qaqc_crm.csv, qaqc_blanks.csv, qaqc_duplicates.csv and summaries")
    issues = pd.concat([res.crm[res.crm["status"].isin(["fail", "warning"])].assign(level=lambda d: d["status"].map(
        {"fail": "error", "warning": "warning"}), check="crm", message=lambda d: d["standard_id"] + " " + d["grade"]
        + " z = " + d["z"].round(2).astype(str) + " " + d["note"].fillna("")),
                        res.blanks[res.blanks["status"] != "pass"].assign(
                            level="error", check="blank", message=lambda d: d["grade"] + " " + d["result"].astype(str)
                            + " above " + d["limit"].astype(str))], ignore_index=True)
    return RunResult(lines, issues[[c for c in ("batch", "sample_id", "level", "check", "message")
                                    if c in issues.columns]] if len(issues) else pd.DataFrame())


def run_recon_chain(files, p, out: Path) -> RunResult:
    from minegeo.production import mill_stage, read_template
    from minegeo.reconciliation import reconcile_period
    from minegeo.reporting import report_pack
    from minegeo.survey import read_surface

    mill = None
    if files.get("mill"):
        chk = read_template(files["mill"], "mill_feed")
        feed = chk.ready
        if p.get("mill_from"):
            feed = feed[feed["date"] >= pd.Timestamp(p["mill_from"])]
        if p.get("mill_to"):
            feed = feed[feed["date"] <= pd.Timestamp(p["mill_to"])]
        mill = mill_stage(feed) if len(feed) else None
    mined = _csv(files["mined"]) if files.get("mined") else None
    period = str(p["period"]).strip() or "period"
    resource, gc = _csv(files["resource"]), _csv(files["gc"])
    swaps: list[str] = []
    rule = _rule_for(p["ore_rule"], resource.columns, swaps)
    stages, factors, falls = reconcile_period(resource, gc, read_surface(files["before"]), read_surface(files["after"]),
                                              period, rule, mill=mill, mined=mined, partial=bool(p.get("partial")))
    stages.to_csv(out / "recon_stages.csv", index=False)
    factors.to_csv(out / "recon_factors.csv", index=False)
    for g, w in falls.items():
        w.to_csv(out / f"recon_waterfall_{g}.csv", index=False)
    totals = stages.groupby("stage", sort=False)["dry_t"].sum()
    report_pack(out / "recon_report_pack.xlsx", {"Factors": factors, **{f"Waterfall {g}": w for g, w in falls.items()},
                                                 "Stages": stages},
                title=f"Reconciliation {period}", period=period)
    lines = list(dict.fromkeys(swaps)) + [f"period {period}, ore = {rule}: " + ", ".join(
        f"{s} {t:,.0f} t" for s, t in totals.items())]
    for _, r in factors.iterrows():
        lines.append(f"  {r['factor']} {r['grade']}: tonnage {r['tonnage_factor']:.2f}, grade {r['grade_factor']:.2f}, "
                     f"metal {r['metal_factor']:.2f}" if r["status"] == "ok" else f"  {r['factor']} {r['grade']}: "
                     f"{r['status']}")
    if mill is None:
        lines.append("no mill feed given: F2 and F3 need the mill stage")
    lines.append("-> recon_stages.csv, recon_factors.csv, recon_waterfall_*.csv, recon_report_pack.xlsx")
    return RunResult(lines)


def run_recon(files, p, out: Path) -> RunResult:
    from minegeo.reconciliation import reconcile

    table = _csv(files["stages"])
    grades = _pairs(p["grades"])
    factors = {k: tuple(s.strip() for s in v.split("/", 1)) for k, v in _pairs(p["factors"]).items()}
    for k, v in factors.items():
        if len(v) != 2:
            raise ValueError(f"factor {k} should look like {k}=actual/reference")
    res = reconcile(table, grades, factors)
    res.to_csv(out / "recon_factors.csv", index=False)
    return RunResult([f"{len(res)} factor rows for {', '.join(factors)} -> recon_factors.csv"])


def _block_size(text: str) -> tuple[float, float, float]:
    parts = [float(v) for v in str(text).replace(";", ",").split(",") if v.strip()]
    if len(parts) == 1:
        parts *= 3
    if len(parts) != 3 or min(parts) <= 0:
        raise ValueError("block size should be one number or three numbers (x, y, z), e.g. 5, 5, 5")
    return tuple(parts)


def run_estimate(files, p, out: Path) -> RunResult:
    from minegeo.blockmodel import idw, make_grid
    from minegeo.core.contract import grade_columns

    comps = _csv(files["composites"])
    missing = [c for c in ("x", "y", "z") if c not in comps.columns]
    if missing:
        raise ValueError("the composites need x, y, z coordinates - run Composite samples with collar and survey "
                         "files first")
    if files.get("blocks"):
        blocks = _csv(files["blocks"])
        blocks = blocks.drop(columns=[c for c in grade_columns(blocks.columns)] +
                             [c for c in ("n_samples", "nearest_m", "est_method") if c in blocks.columns])
        source = "block file"
    else:
        dx, dy, dz = _block_size(p["block_size"])
        lo = comps[["x", "y", "z"]].min().to_numpy()
        hi = comps[["x", "y", "z"]].max().to_numpy()
        count = tuple(int(max(1, -(-(h - lw) // s))) for lw, h, s in zip(lo, hi, (dx, dy, dz)))
        blocks = make_grid(tuple(lo), (dx, dy, dz), count)
        source = f"grid of {count[0]} x {count[1]} x {count[2]} blocks over the composites"
    by_domain = bool(p.get("by_domain")) and "domain" in blocks.columns and "domain" in comps.columns
    est = idw(blocks, comps, power=float(p["power"]), radius=float(p["radius"]),
              max_samples=int(float(p["max_samples"])), min_samples=int(float(p["min_samples"])), by_domain=by_domain)
    est.to_csv(out / "block_model_idw.csv", index=False)
    grades = list(grade_columns(est.columns))
    done = int(est[grades[0]].notna().sum()) if grades else 0
    return RunResult([f"{len(est)} blocks ({source}); {done} estimated by IDW, {len(est) - done} left empty "
                      f"(fewer than {int(float(p['min_samples']))} composites within {float(p['radius']):g} m)",
                      "by domain" if by_domain else "without domains", "-> block_model_idw.csv"])


def _blocks_for(files, comps: pd.DataFrame, block_size: str) -> tuple[pd.DataFrame, str]:
    from minegeo.blockmodel import make_grid
    from minegeo.core.contract import grade_columns

    if files.get("blocks"):
        blocks = _csv(files["blocks"])
        drop = list(grade_columns(blocks.columns)) + [c for c in ("n_samples", "nearest_m", "est_method", "kv",
                                                                    "slope") if c in blocks.columns]
        return blocks.drop(columns=drop), "block file"
    dx, dy, dz = _block_size(block_size)
    lo, hi = comps[["x", "y", "z"]].min().to_numpy(), comps[["x", "y", "z"]].max().to_numpy()
    count = tuple(int(max(1, -(-(h - lw) // s))) for lw, h, s in zip(lo, hi, (dx, dy, dz)))
    return make_grid(tuple(lo), (dx, dy, dz), count), f"grid of {count[0]} x {count[1]} x {count[2]} blocks"


def run_kriging(files, p, out: Path) -> RunResult:
    from minegeo.blockmodel import kriging, parse_variogram
    from minegeo.core.contract import grade_columns

    comps = _csv(files["composites"])
    if not {"x", "y", "z"} <= set(comps.columns):
        raise ValueError("the composites need x, y, z coordinates - run Composite samples with collar and survey "
                         "files first")
    model = parse_variogram(p["variogram"], float(p["azimuth"]), float(p["dip"]), float(p["rake"]))
    pre: list[str] = []
    comps = _top_cut(comps, p.get("top_cut", ""), pre)
    blocks, source = _blocks_for(files, comps, p["block_size"])
    if str(p.get("wireframes") or "").strip():
        comps, blocks = _wireframe_domain(p["wireframes"], str(p.get("wireframe_domain") or "ORE"), comps, blocks,
                                          pre)
    grades = _pick_grades(comps.columns, p.get("grades", ""))
    if grades is not None and "density" in comps.columns and p.get("density", True) not in (False, "false", ""):
        grades = [*grades, "density"]
    by_domain = bool(p.get("by_domain")) and "domain" in blocks.columns and "domain" in comps.columns
    disc = tuple(int(float(v)) for v in str(p["discretisation"]).replace(",", " ").split())
    if len(disc) != 3:
        raise ValueError("discretisation should be three whole numbers, e.g. 2 2 2")
    est = kriging(blocks, comps, model, grades, search_factor=float(p["search_factor"]),
                  max_samples=int(float(p["max_samples"])), min_samples=int(float(p["min_samples"])),
                  discretisation=disc, by_domain=by_domain)
    est.to_csv(out / "block_model_ok.csv", index=False)
    g = list(grade_columns(est.columns))
    done = int(est[g[0]].notna().sum()) if g else 0
    lines = pre + [f"{len(est)} blocks ({source}); {done} estimated by ordinary kriging, {len(est) - done} left empty",
             f"variogram: {model.describe()}",
             "by domain" if by_domain else "without domains"]
    if done:
        lines.append(f"median slope of regression {est['slope'].median():.2f} (closer to 1 is better)")
    if "density" in est.columns and est["density"].notna().any():
        lines.append(f"density estimated too: mean {est['density'].mean():.2f} t/m3 (tonnes use it)")
    lines.append("-> block_model_ok.csv")
    return RunResult(lines)


def run_variogram(files, p, out: Path) -> RunResult:
    from minegeo.blockmodel import directional_model, experimental, fit_spherical, variogram_text

    comps = _csv(files["composites"])
    if p.get("domain"):
        if "domain" not in comps.columns:
            raise ValueError("the composites have no domain column")
        comps = comps[comps["domain"].astype(str) == str(p["domain"])]
        if comps.empty:
            raise ValueError(f"no composites in domain {p['domain']!r}")
    notes: list[str] = []
    grade = _grade_or_fail(comps.columns, p["grade"], "composites", notes)
    lag, n = float(p["lag"]), int(float(p["n_lags"]))
    omni = experimental(comps, grade, lag, n)
    omni.insert(0, "direction", "omnidirectional")
    lines = notes + [f"{len(comps)} composites{' in domain ' + str(p['domain']) if p.get('domain') else ''}, "
                     f"variance {comps[grade].var():.4g}"]
    try:
        f = fit_spherical(omni)
        lines.append(f"omnidirectional fit: nugget {f['nugget']:.3g}, sill {f['sill']:.3g}, range {f['range']:.0f} m")
    except ValueError as exc:
        lines.append(f"omnidirectional fit not possible: {exc}")
    table = omni
    try:
        model, dirs = directional_model(comps, grade, lag, n, azimuth=float(p["azimuth"]), dip=float(p["dip"]),
                                        angle_tol=float(p["angle_tol"]))
        table = pd.concat([omni, dirs], ignore_index=True)
        text = variogram_text(model)
        lines.append(f"starting model for kriging (azimuth {float(p['azimuth']):g}, dip {float(p['dip']):g}): {text}")
        (out / "variogram_model.txt").write_text(
            f"{text}\nazimuth={float(p['azimuth']):g} dip={float(p['dip']):g} rake=0\n"
            "Check the fit against variogram_points.csv before using it.\n", encoding="utf-8")
    except ValueError as exc:
        lines.append(f"directional fit not possible: {exc}")
    table.to_csv(out / "variogram_points.csv", index=False)
    lines.append("-> variogram_points.csv, variogram_model.txt")
    return RunResult(lines)


def run_report_pack(files, p, out: Path) -> RunResult:
    from minegeo.reporting import kind_of, report_pack

    names = {"recon": "Reconciliation", "classes": "Cut-off classes", "mined": "Mined", "ledger": "Stockpile",
             "met_balance": "Plant recovery", "extra": "Other"}
    tables = {names[k]: _csv(v) for k, v in files.items() if v}
    if not tables:
        raise ValueError("choose at least one result file")
    path = report_pack(out / "report_pack.xlsx", tables, title=p["title"], period=p.get("period", ""),
                       notes=p.get("notes", ""), prepared_by=p.get("prepared_by", ""))
    lines = [f"{len(tables)} section(s): " + ", ".join(f"{k} ({kind_of(v)})" for k, v in tables.items()),
             f"-> {path.name}"]
    return RunResult(lines)


def _floats(text: str) -> list[float]:
    vals = [float(v) for v in str(text).replace(";", ",").split(",") if v.strip()]
    if not vals:
        raise ValueError("give at least one number")
    return vals


def run_ore_probability(files, p, out: Path) -> RunResult:
    import json

    from minegeo.gradecontrol import classify_probability, indicator_variogram, ore_probability, slider_data

    comps = _csv(files["composites"])
    if not {"x", "y", "z"} <= set(comps.columns):
        raise ValueError("the composites need x, y, z coordinates - run Composite samples with collar and survey "
                         "files first")
    swaps: list[str] = []
    grade = _grade_or_fail(comps.columns, p["grade"], "composites", swaps)
    cutoffs = sorted(set(_floats(p["cutoffs"]) + [float(p["cutoff"])]))
    rng = [float(v) for v in str(p["ranges"]).split("/")]
    rng = rng * 3 if len(rng) == 1 else rng
    if len(rng) != 3:
        raise ValueError("indicator ranges should be major/semi/minor, e.g. 40/25/10")
    model = indicator_variogram(rng, float(p["nugget_fraction"]), float(p["azimuth"]), float(p["dip"]))
    blocks, source = _blocks_for(files, comps, p["block_size"])
    by_domain = bool(p.get("by_domain")) and "domain" in blocks.columns and "domain" in comps.columns
    prob = ore_probability(blocks, comps, grade, cutoffs, model, max_samples=int(float(p["max_samples"])),
                           min_samples=int(float(p["min_samples"])), by_domain=by_domain)
    if files.get("blocks") and grade not in prob.columns:
        src = _csv(files["blocks"])
        if grade in src.columns:
            prob[grade] = src[grade].to_numpy()
    tag = f"P_{float(p['cutoff']):g}"
    req = float(p["required"])
    prob["ore_class"] = classify_probability(prob[tag], req)
    prob.to_csv(out / "blocks_probability.csv", index=False)
    density = "density" if "density" in prob.columns else 2.7
    (out / "probability.json").write_text(json.dumps(slider_data(prob, grade, cutoffs, density)), encoding="utf-8")
    t = prob["dx"] * prob["dy"] * prob["dz"] * (prob["density"] if density == "density" else density)
    cuts = ", ".join(f"{c:g}" for c in cutoffs)
    lines = swaps + [f"{len(prob)} blocks ({source}); probability of {grade} >= each of {cuts}",
                     f"at cut-off {float(p['cutoff']):g} and required probability {req:.0%}:"]
    for cls in ("Ore", "Uncertain", "Waste", "Unestimated"):
        m = prob["ore_class"] == cls
        if m.any():
            lines.append(f"  {cls}: {int(m.sum())} blocks, {t[m].sum():,.0f} t")
    lines.append("-> blocks_probability.csv; move the sliders below to try other cut-offs and probabilities")
    return RunResult(lines)


def run_ore_map(files, p, out: Path) -> RunResult:
    from minegeo.digmap import propose_polygons

    blocks = _csv(files["blocks"])
    if not p.get("crs"):
        raise ValueError("give the coordinate system of the blocks, e.g. EPSG:32633, or the name of a local mine grid")
    swaps: list[str] = []
    rule = _rule_for(p["rule"], blocks.columns, swaps)
    try:
        ore = blocks.eval(rule).astype(bool)
    except Exception as exc:  # noqa: BLE001 - shown to the user in plain words
        raise ValueError(f"the ore rule '{p['rule']}' could not be read ({exc}); the grade columns of the block "
                         f"file are: {_grades_text(blocks.columns)}") from exc
    polys, owner = propose_polygons(blocks, ore, min_width=float(p["min_width"]), crs=p["crs"],
                                    prefix=p.get("prefix") or "ORE")
    blocks["polygon_id"] = owner
    polys.to_csv(out / "ore_polygons.csv", index=False)
    blocks.to_csv(out / "blocks_with_polygons.csv", index=False)
    lines = list(dict.fromkeys(swaps)) + [f"{int(ore.sum())} ore blocks (rule: {rule}) -> {len(polys)} draft polygons, "
                                          f"minimum width "
             f"{float(p['min_width']):g} m"]
    if len(polys):
        lost = int(ore.sum()) - int(polys["blocks"].sum())
        lines.append(f"{polys['tonnes'].sum():,.0f} t inside polygons; {lost} ore blocks too narrow to mine left out")
    lines.append("-> ore_polygons.csv (WKT: open in QGIS as delimited text, edit, then run Polygon tonnes and "
                 "Approve polygons)")
    return RunResult(lines)


def run_polygon_tonnes(files, p, out: Path) -> RunResult:
    from minegeo.digmap import polygon_tonnes

    polys, blocks = _csv(files["polygons"]), _csv(files["blocks"])
    for col in ("polygon_id", "wkt"):
        if col not in polys.columns:
            raise ValueError(f"the polygon file needs a {col!r} column")
    cls = p.get("class_col") or None
    if cls and cls not in blocks.columns:
        cls = None
    density = "density" if "density" in blocks.columns else float(p["density"])
    t = polygon_tonnes(polys, blocks, density=density, class_col=cls, bench_rl=p.get("bench_rl") or "centre")
    t.to_csv(out / "polygon_tonnes.csv", index=False)
    lines = [f"{len(polys)} polygons, {t['tonnes'].sum():,.0f} t in total"
             + (f", split by block {cls}" if cls else "")]
    for pid, g in t.groupby("polygon_id"):
        lines.append(f"  {pid}: " + ", ".join(f"{r['class']} {r['tonnes']:,.0f} t" for _, r in g.iterrows()))
        if len(lines) > 12:
            lines.append("  ... (all polygons in polygon_tonnes.csv)")
            break
    lines.append("-> polygon_tonnes.csv")
    return RunResult(lines)


def run_approve(files, p, out: Path) -> RunResult:
    from minegeo.digmap import approve

    polys = _csv(files["polygons"])
    ids = "all" if str(p["ids"]).strip().lower() in ("", "all") else str(p["ids"]).replace(";", ",").split(",")
    done = approve(polys, ids, p["by"], p.get("comment", ""))
    done.to_csv(out / "polygons_approved.csv", index=False)
    n = int((done["status"] == "approved").sum())
    return RunResult([f"{n} of {len(done)} polygons approved by {p['by']}", "-> polygons_approved.csv"])


def run_cutoff(files, p, out: Path) -> RunResult:
    from minegeo.gradecontrol import class_summary, classify, equivalent_factors, metal_equivalent

    blocks = _csv(files["blocks"])
    lines = []
    if p["mode"] == "any grade above its cut-off":
        swaps: list[str] = []
        ore = _map_grades({k: float(v) for k, v in _pairs(p["ore"]).items()}, blocks.columns, swaps)
        mineral = _map_grades({k: float(v) for k, v in _pairs(p["mineralised"]).items()}, blocks.columns, swaps)
        skipped = sorted(c for c in {**ore, **mineral} if c not in blocks.columns)
        if len(skipped) == len({**ore, **mineral}):
            raise ValueError(f"none of the cut-off grades ({', '.join(skipped)}) is a column of the block file; its "
                             f"grade columns are: {_grades_text(blocks.columns)}")
        lines.extend(dict.fromkeys(swaps))
        blocks["class"] = classify(blocks, [("Ore", ore), ("Mineralised", mineral)], mode="any")
        rule = " or ".join(f"{k} >= {v:g}" for k, v in ore.items() if k in blocks.columns)
        lines.append(f"Ore when {rule}")
        if skipped:
            lines.append(f"not in this block model, so not used: {', '.join(skipped)}")
    else:
        swaps = []
        base = p["base"]
        factors = equivalent_factors(base, {k: float(v) for k, v in _pairs(p["prices"]).items()},
                                     {k: float(v) for k, v in _pairs(p["recoveries"]).items()},
                                     {k: float(v) for k, v in _pairs(p["payables"]).items()})
        factors = _map_grades(factors, blocks.columns, swaps)
        lines.extend(dict.fromkeys(swaps))
        absent = sorted(k for k in factors if k not in blocks.columns)
        factors = {k: v for k, v in factors.items() if k in blocks.columns}
        if not factors:
            raise ValueError("none of the priced grades is a column of the block file; its grade columns are: "
                             f"{_grades_text(blocks.columns)}")
        if absent:
            lines.append(f"not in this block model, so not counted: {', '.join(absent)}")
        eq = base.split("_")[0] + "Eq_" + base.split("_")[1]
        blocks[eq] = metal_equivalent(blocks, factors)
        blocks["class"] = classify(blocks, [("Ore", float(p["eq_ore"])), ("Mineralised", float(p["eq_mineral"]))],
                                   mode="equivalent", column=eq)
        lines.append(f"{eq} = " + " + ".join(f"{v:.4g} x {k}" for k, v in factors.items()))
        lines.append(f"Ore when {eq} >= {float(p['eq_ore']):g}")
    density = "density" if "density" in blocks.columns else float(p["density"])
    summ = class_summary(blocks, "class", density)
    blocks.to_csv(out / "blocks_classified.csv", index=False)
    summ.to_csv(out / "class_summary.csv", index=False)
    for _, r in summ.iterrows():
        lines.append(f"{r['class']}: {r['blocks']} blocks, {r['tonnes']:,.0f} t")
    lines.append("-> blocks_classified.csv, class_summary.csv")
    return RunResult(lines)


def run_depletion(files, p, out: Path) -> RunResult:
    from minegeo.gradecontrol import class_summary
    from minegeo.survey import deplete_between_surfaces, deplete_fraction, read_surface

    blocks = _csv(files["blocks"])
    before, after = read_surface(files["before"]), read_surface(files["after"])
    partial = bool(p.get("partial"))
    frac = deplete_fraction(blocks, before, after, int(float(p.get("subdivisions", 4)))) if partial else \
        deplete_between_surfaces(blocks, before, after).astype(float)
    sel = blocks[frac > 0].copy()
    sel["mined_part"] = frac[frac > 0]
    sel["class"] = sel["class"] if "class" in sel.columns else "Mined"
    sel.to_csv(out / "mined_blocks.csv", index=False)
    density = "density" if "density" in sel.columns else float(p["density"])
    if len(sel):
        rho = sel[density] if isinstance(density, str) else density
        summ = class_summary(sel.assign(_rho=rho * sel["mined_part"]), "class", "_rho")
    else:
        summ = pd.DataFrame()
    summ.to_csv(out / "mined_summary.csv", index=False)
    how = "partial blocks" if partial else "block-centre test"
    lines = [f"{len(sel)} of {len(blocks)} blocks touched between the two surveys ({how})"]
    for _, r in summ.iterrows():
        lines.append(f"{r['class']}: {r['tonnes']:,.0f} t")
    lines.append("-> mined_blocks.csv, mined_summary.csv")
    return RunResult(lines)


def run_production_update(files, p, out: Path) -> RunResult:
    from minegeo.production import mined_summary, save_version, start_model, update
    from minegeo.survey import deplete_between_surfaces, deplete_fraction, read_surface

    model = start_model(_csv(files["model"]))
    before, after = read_surface(files["before"]), read_surface(files["after"])
    if p.get("partial"):
        frac = deplete_fraction(model, before, after, int(float(p["subdivisions"])))
    else:
        frac = deplete_between_surfaces(model, before, after).astype(float)
    period = str(p["period"]).strip()
    model, inc = update(model, frac, period)
    density = "density" if "density" in model.columns else float(p["density"])
    cls = p.get("class_col") or None
    summ, parcels = mined_summary(model, period, density=density, class_col=cls if cls in model.columns else None)
    path = save_version(model, out, period, summ)
    summ.to_csv(out / "mined_summary.csv", index=False)
    parcels.to_csv(out / "recon_stage_mined.csv", index=False)
    lines = [f"period {period}: {int((inc > 0).sum())} blocks mined ("
             f"{'partial blocks' if p.get('partial') else 'block-centre test'}), {summ['tonnes'].sum():,.0f} t"]
    for _, r in summ.iterrows():
        lines.append(f"  {r['class']}: {r['tonnes']:,.0f} t")
    lines.append(f"-> {path.name} (use it as the model for the next period), mined_summary.csv, "
                 "recon_stage_mined.csv (the 'mined' stage for reconciliation)")
    return RunResult(lines)


RESIDUAL = ("equal", "keep", "drop")
SURFACES = ".csv,.txt,.xyz,.asc,.dxf,.tif,.tiff"
TABLE_CHOICES = ("collar", "survey", "interval", "block", "polygon")

RECIPES: list[Recipe] = [
    Recipe("db_read", "A", "Read from a database",
           "Read collar, survey and assay intervals from a DuckDB, SQLite, Access or ODBC database (read-only) "
           "through a source file, check them and save them as CSV files.",
           (),
           (Param("source", "Source file (.yaml)", "text", "",
                  help="Leave empty to use the database connected on the home page."),
            Param("params", "Query values (name=value, ...)", "text", "",
                  help="For example dataset=PRJ1. Leave empty to use the values in the source file.")),
           run_db_read),
    Recipe("validate", "A", "Check a data file",
           "Check a collar, survey, assay (interval), block or polygon file against the MineGeo data contract.",
           (FileInput("data", "Data file (CSV)", demo="assay"),
            FileInput("collar", "Collar file, to check holes and depths (optional)", False, demo="collar")),
           (Param("table", "The file is a", "choice", "interval", TABLE_CHOICES),),
           run_validate, demo_params={"table": "interval"}),
    Recipe("desurvey", "A", "Desurvey drillholes",
           "Hole traces by minimum curvature, and coordinates of every sample interval.",
           (FileInput("collar", "Collar file (CSV)", demo="collar"),
            FileInput("survey", "Survey file (CSV)", demo="survey"),
            FileInput("intervals", "Sample intervals (optional)", False, demo="assay")),
           (Param("ends", "Also give the start and end coordinates of each interval", "check", False),),
           run_desurvey),
    Recipe("qaqc", "A", "Assay QA/QC",
           "CRMs (bias % and 2 SD / 3 SD), blanks and duplicates (HARD), with pass / check / fail per batch; QC that "
           "cannot be judged is left out.",
           (FileInput("assays", "Assays with sample_id, batch, sample_type, standard_id, parent_id (CSV)",
                      demo="qaqc_assays"),
            FileInput("certificates", "CRM certificates: standard_id, grade, certified, sd (CSV)", False,
                      demo="qaqc_certificates")),
           (Param("crm_codes", "Sample types that are CRMs", "text", "CRM, STD"),
            Param("blank_codes", "Sample types that are blanks", "text", "BLK, BLANK"),
            Param("blank_limits", "Blank limits (grade=maximum)", "text", "Au_gpt=0.05"),
            Param("duplicate_limits", "Duplicate limits, HARD % (type=limit)", "text", "FDUP=20, CDUP=10, PDUP=10"),
            Param("min_mean", "Do not judge duplicate pairs with a mean below (grade=value)", "text", "Au_gpt=0.05"),
            Param("elements", "Elements to judge (empty = every grade)", "text", "Au, Cu, Zn",
                  "One grade column per element: g/t, ppm or % before ppb"),
            Param("crm_pass_pct", "CRM: pass when |bias| is at most (%)", "number", 5.0),
            Param("crm_fail_pct", "CRM: fail when |bias| is over (%) and beyond the fail SD", "number", 10.0),
            Param("crm_warn_sd", "CRM: warning beyond (SD)", "number", 2.0),
            Param("crm_fail_sd", "CRM: fail beyond (SD)", "number", 3.0),
            Param("batch_crm_fails", "A batch fails at this many failed CRMs (or any failed blank)", "number", 2),
            Param("warnings_pass", "CRM warnings (between the pass and fail limits) still pass the batch", "check",
                  True)),
           run_qaqc_task),
    Recipe("db_check", "A", "Check a database import file",
           "Check a CSV or Excel file against a database import profile before loading it.",
           (FileInput("data", "File to import (CSV or Excel)", accept=".csv,.xlsx"),
            FileInput("profile", "Import profile (.yaml)", accept=".yaml,.yml")),
           (Param("table", "Database table", "text", ""),), run_db_check),
    Recipe("db_export", "A", "Export to the database",
           "Turn a MineGeo collar, survey or interval file into a database import file with an export mapping, "
           "and check it against the import profile.",
           (FileInput("data", "MineGeo file (CSV)"),
            FileInput("mapping", "Export mapping (.yaml)", accept=".yaml,.yml"),
            FileInput("profile", "Import profile (.yaml), to check the rows (optional)", False, accept=".yaml,.yml")),
           (Param("constants", "Values for every row", "text", "",
                  "e.g. DataSet=PRJ1, Sample_Type=RC - these override the mapping's constants"),), run_db_export),
    Recipe("composite", "B", "Composite samples",
           "Composite sample intervals to a fixed length, breaking at domain changes.",
           (FileInput("intervals", "Sample intervals (CSV)", demo="assay"),
            FileInput("collar", "Collar file, to add coordinates (optional)", False, demo="collar"),
            FileInput("survey", "Survey file (optional)", False, demo="survey")),
           (Param("length", "Composite length (m)", "number", 2.0),
            Param("residual", "End of each run", "choice", "equal", RESIDUAL,
                  "equal: equal lengths, no short end piece; keep: short last piece; drop: drop a short last piece"),
            Param("min_coverage", "Minimum part of a composite that must have a grade", "number", 0.5),
            Param("by_domain", "Break composites where the domain changes", "check", True),
            Param("top_cut", "Top-cut (grade=cap, ...)", "text", "",
                  "e.g. Au_ppm=15; the uncapped grade is kept as <grade>_uncut")),
           run_composite),
    Recipe("estimate", "B", "Estimate block grades (IDW)",
           "Inverse-distance estimation by domain - the Simple level. Use your block file, or a grid over the "
           "composites.",
           (FileInput("composites", "Composites with x, y, z (CSV)", demo="composites"),
            FileInput("blocks", "Block file with x, y, z, dx, dy, dz, domain (optional)", False, demo="blocks")),
           (Param("block_size", "Block size if there is no block file (m)", "text", "5, 5, 5"),
            Param("radius", "Search radius (m)", "number", 50.0),
            Param("power", "Inverse-distance power", "number", 2.0),
            Param("max_samples", "Most composites per block", "number", 16),
            Param("min_samples", "Fewest composites per block", "number", 2),
            Param("by_domain", "Use only composites of the block's domain", "check", True)), run_estimate),
    Recipe("variogram", "B", "Variogram (Expert level)",
           "Experimental variograms of one grade (omnidirectional and along major / semi / minor axes) and a "
           "fitted starting model to paste into the kriging form.",
           (FileInput("composites", "Composites with x, y, z (CSV)", demo="gc_composites"),),
           (Param("grade", "Grade column", "text", "Au_gpt"),
            Param("domain", "Only this domain (empty = all)", "text", ""),
            Param("lag", "Lag (m)", "number", 5.0), Param("n_lags", "Number of lags", "number", 15),
            Param("azimuth", "Major axis azimuth (degrees)", "number", 0.0),
            Param("dip", "Major axis dip (degrees, down positive)", "number", 0.0),
            Param("angle_tol", "Angle tolerance (degrees)", "number", 22.5)), run_variogram,
           demo_params={"domain": "VEIN"}),
    Recipe("kriging", "B", "Estimate block grades (kriging)",
           "Ordinary block kriging by domain - the Standard level. Type the variogram from the resource report or "
           "paste the model from the Variogram task.",
           (FileInput("composites", "Composites with x, y, z (CSV)", demo="gc_composites"),
            FileInput("blocks", "Block file with x, y, z, dx, dy, dz, domain (optional)", False, demo="gc_blocks")),
           (Param("variogram", "Variogram", "text", "nugget=0.2; sph 0.8 40/25/10",
                  "nugget, then structures: type (sph, exp, gau), sill, major/semi/minor ranges"),
            Param("azimuth", "Major axis azimuth (degrees)", "number", 0.0),
            Param("dip", "Major axis dip (degrees, down positive)", "number", 0.0),
            Param("rake", "Rake (degrees)", "number", 0.0),
            Param("search_factor", "Search ellipsoid = ranges x", "number", 1.0),
            Param("max_samples", "Most composites per block", "number", 16),
            Param("min_samples", "Fewest composites per block", "number", 4),
            Param("discretisation", "Block discretisation (x y z)", "text", "2 2 2"),
            Param("block_size", "Block size if there is no block file (m)", "text", "5, 5, 5"),
            Param("by_domain", "Use only composites of the block's domain", "check", True),
            Param("grades", "Grades to estimate (empty = every grade)", "text", "",
                  "Elements or columns, e.g. Au, Cu or Au_ppm"),
            Param("top_cut", "Top-cut before kriging (grade=cap, ...)", "text", "", "e.g. Au_ppm=15"),
            Param("wireframes", "Estimate only inside wireframes (file paths or patterns, ; separated)", "text", "",
                  "Surpac .str/.dtm or Micromine .tridb, e.g. D:/model/*_unit_*.str"),
            Param("wireframe_domain", "Domain name for the wireframes", "text", "ORE"),
            Param("density", "Also estimate density when the composites have it", "check", True)), run_kriging),
    Recipe("cutoff_classes", "C", "Cut-off classes",
           "Ore, mineralised or waste for every block, by grade cut-offs or one metal equivalent; tonnes, grade "
           "and metal per class.",
           (FileInput("blocks", "Block model (CSV)", demo="gc_blocks"),),
           (Param("mode", "Decide by", "choice", "any grade above its cut-off",
                  ("any grade above its cut-off", "metal equivalent")),
            Param("ore", "Ore cut-offs", "text", "Au_gpt=1, Cu_pct=1, Zn_pct=1", "grade=cut-off, separated by commas"),
            Param("mineralised", "Mineralised cut-offs", "text", "Au_gpt=0.1, Cu_pct=0.1, Zn_pct=0.3"),
            Param("base", "Equivalent: base grade", "text", "Cu_pct"),
            Param("prices", "Equivalent: prices ($/oz for g/t, $/t for %)", "text",
                  "Au_gpt=3760, Ag_gpt=46, Cu_pct=12100, Zn_pct=3540"),
            Param("recoveries", "Equivalent: recoveries (0-1)", "text",
                  "Au_gpt=0.65, Ag_gpt=0.65, Cu_pct=0.88, Zn_pct=0.85"),
            Param("payables", "Equivalent: payables (0-1)", "text",
                  "Au_gpt=0.9, Ag_gpt=0.9, Cu_pct=0.965, Zn_pct=0.85"),
            Param("eq_ore", "Equivalent: ore cut-off", "number", 0.8),
            Param("eq_mineral", "Equivalent: mineralised cut-off", "number", 0.1),
            Param("density", "Density if the blocks have none (t/m3)", "number", 2.7)), run_cutoff),
    Recipe("ore_probability", "C", "Grade control: ore probability",
           "Chance that each block is above the cut-off (indicator kriging); ore, uncertain or waste for a required "
           "probability, with cut-off and probability sliders on a bench plan.",
           (FileInput("composites", "GC composites with x, y, z (CSV)", demo="gc_composites"),
            FileInput("blocks", "Block file with x, y, z, dx, dy, dz, domain (optional)", False, demo="gc_blocks")),
           (Param("grade", "Grade column", "text", "Au_gpt"),
            Param("cutoff", "Cut-off", "number", 1.0),
            Param("cutoffs", "Other cut-offs for the slider", "text", "0.5, 1.5, 2, 3"),
            Param("required", "Required probability (0.5-1)", "number", 0.7),
            Param("ranges", "Indicator variogram ranges major/semi/minor (m)", "text", "40/25/10"),
            Param("nugget_fraction", "Indicator nugget (part of the sill, 0-0.9)", "number", 0.2),
            Param("azimuth", "Major axis azimuth (degrees)", "number", 0.0),
            Param("dip", "Major axis dip (degrees, down positive)", "number", 0.0),
            Param("max_samples", "Most composites per block", "number", 16),
            Param("min_samples", "Fewest composites per block", "number", 4),
            Param("block_size", "Block size if there is no block file (m)", "text", "5, 5, 5"),
            Param("by_domain", "Use only composites of the block's domain", "check", True)), run_ore_probability),
    Recipe("ore_map", "C", "Ore polygons (Digmap)",
           "Propose ore polygons per bench from the ore blocks, honouring the minimum mining width. Proposals stay "
           "draft until approved; edit them in QGIS.",
           (FileInput("blocks", "Block model (CSV)", demo="gc_blocks"),),
           (Param("rule", "A block is ore when", "text", "Au_gpt >= 1",
                  "e.g. Au_gpt >= 1, or ore_class == 'Ore' after the ore-probability task"),
            Param("min_width", "Minimum mining width (m)", "number", 10.0),
            Param("crs", "Coordinate system of the blocks", "text", "",
                  "e.g. EPSG:32633, or the name of a local mine grid; written on every polygon for QGIS"),
            Param("prefix", "Polygon name prefix", "text", "ORE")), run_ore_map,
           demo_params={"crs": "LOCAL:MINE_GRID"}),
    Recipe("polygon_tonnes", "C", "Polygon and blast tonnes",
           "Tonnes, grade and metal inside ore polygons, blast outlines or dig blocks, split by block class.",
           (FileInput("polygons", "Polygons (CSV with polygon_id, wkt, optional bench)", demo="ore_polygons"),
            FileInput("blocks", "Block model (CSV)", demo="gc_blocks")),
           (Param("class_col", "Split by this block column (optional)", "text", "class"),
            Param("bench_rl", "The bench elevation in the polygon file is the", "choice", "centre",
                  ("centre", "floor", "top"), "centre = block centre (MineGeo polygons); floor or top of the bench"),
            Param("density", "Density if the blocks have none (t/m3)", "number", 2.7)), run_polygon_tonnes,
           demo_params={"bench_rl": "floor"}),
    Recipe("approve", "C", "Approve polygons",
           "Mark polygons approved with name, date and comment (draft until a person approves).",
           (FileInput("polygons", "Polygons (CSV)", demo="ore_polygons"),),
           (Param("ids", "Polygons to approve (comma-separated ids, or all)", "text", "all"),
            Param("by", "Approved by", "text", ""),
            Param("comment", "Comment", "text", "")), run_approve,
           demo_params={"by": "Demo Geologist", "comment": "demo approval"}),
    Recipe("prod_template", "D", "Production templates",
           "Excel templates for truck movements, stockpile movements, mill feed and the metallurgical balance.",
           params=(Param("table", "Template", "choice", "all", ("all", "movements", "stockpile", "mill_feed",
                                                                "met_balance")),
                   Param("elements", "Grade columns", "text", "Au=g/t, Ag=g/t, Cu=%, Zn=%, Pb=%",
                         "element=unit, separated by commas")),
           run=run_prod_template),
    Recipe("prod_check", "D", "Check a filled production template",
           "Check a filled template; stockpile files also get the ledger, plant files the recoveries.",
           (FileInput("filled", "Filled template (.xlsx)", accept=".xlsx", demo="stockpile_template"),),
           (Param("sheet", "Sheet to read", "choice", "Data", ("Data", "Example")),
            Param("tolerance", "Metallurgical balance tolerance (%)", "number", 5.0)), run_prod_check),
    Recipe("depletion", "D", "Survey depletion (open pit)",
           "Blocks mined between two surveyed surfaces, whole or partial blocks, with tonnes and grade per class.",
           (FileInput("blocks", "Block model (CSV)", demo="gc_blocks"),
            FileInput("before", "Earlier surface (XYZ / CSV, ESRI .asc, DXF, GeoTIFF)", accept=SURFACES,
                      demo="surface_before"),
            FileInput("after", "Later surface (same formats)", accept=SURFACES, demo="surface_after")),
           (Param("partial", "Count partial blocks (part of each block between the surfaces)", "check", True),
            Param("subdivisions", "Columns per block side for partial blocks", "number", 4),
            Param("density", "Density if the blocks have none (t/m3)", "number", 2.7)), run_depletion),
    Recipe("production_update", "D", "Update the production model",
           "Add one survey period to the production model: what was mined in each block, saved as a new version, "
           "with the period's 'mined' stage for reconciliation.",
           (FileInput("model", "Block model, or the production model of the last period (CSV)", demo="gc_blocks"),
            FileInput("before", "Earlier surface (XYZ / CSV, ESRI .asc, DXF, GeoTIFF)", accept=SURFACES,
                      demo="surface_before"),
            FileInput("after", "Later surface (same formats)", accept=SURFACES, demo="surface_after")),
           (Param("period", "Period name", "text", "", "e.g. 2026-01 or W1"),
            Param("partial", "Count partial blocks", "check", True),
            Param("subdivisions", "Columns per block side for partial blocks", "number", 4),
            Param("class_col", "Split by this block column (optional)", "text", "class"),
            Param("density", "Density if the blocks have none (t/m3)", "number", 2.7)), run_production_update,
           demo_params={"period": "W1"}),
    Recipe("recon_chain", "E", "Reconciliation for a period",
           "Resource and grade-control model ore inside the volume mined between two surveys, against the mill "
           "feed (and mined tonnes if given): F1, F2, F3, MCF, metal waterfalls and a report pack.",
           (FileInput("resource", "Resource block model (CSV)", demo="blocks"),
            FileInput("gc", "Grade-control block model (CSV)", demo="gc_blocks"),
            FileInput("before", "Earlier surface (XYZ / CSV, .asc, DXF, GeoTIFF)", accept=SURFACES,
                      demo="surface_before"),
            FileInput("after", "Later surface (same formats)", accept=SURFACES, demo="surface_after"),
            FileInput("mill", "Filled mill-feed template (.xlsx, optional)", False, accept=".xlsx",
                      demo="mill_template"),
            FileInput("mined", "Mined parcels from Update the production model (optional)", False)),
           (Param("period", "Period name", "text", ""),
            Param("ore_rule", "A block is ore when", "text", "Au_gpt >= 1"),
            Param("mill_from", "Mill feed from date (yyyy-mm-dd, optional)", "text", ""),
            Param("mill_to", "Mill feed to date (yyyy-mm-dd, optional)", "text", ""),
            Param("partial", "Count partial blocks", "check", True)), run_recon_chain,
           demo_params={"period": "W1", "mill_from": "2026-01-05", "mill_to": "2026-01-11"}),
    Recipe("recon", "E", "Reconciliation factors",
           "Tonnage, grade and metal factors between stages (F1, F2, F3 or your own).",
           (FileInput("stages", "Stage table (CSV: period, stage, dry_t, grade columns)", demo="recon_stages"),),
           (Param("grades", "Grade columns and units", "text", "Au_gpt=g/t"),
            Param("factors", "Factors (name=actual/reference)", "text",
                  "F1=gc_model/reserve_model, F2=mill/gc_model")), run_recon,
           demo_params={"grades": "Au_gpt=g/t, Ag_gpt=g/t",
                        "factors": "F1=gc_model/resource_model, F2=mill/gc_model, F3=mill/resource_model, "
                                   "MCF=mined/gc_model"}),
    Recipe("report_pack", "E", "Report pack",
           "One Excel workbook for the day or month: summary with headline numbers and sign-off, every result "
           "table and charts.",
           (FileInput("recon", "Reconciliation factors (optional)", False, demo="recon_factors"),
            FileInput("classes", "Cut-off class summary (optional)", False),
            FileInput("mined", "Mined summary from depletion (optional)", False),
            FileInput("ledger", "Stockpile ledger (optional)", False, demo="stockpile_ledger"),
            FileInput("met_balance", "Plant recoveries (optional)", False, demo="met_balance_recovery"),
            FileInput("extra", "Any other result table (optional)", False)),
           (Param("title", "Title", "text", "Mine geology monthly report"),
            Param("period", "Period", "text", ""),
            Param("notes", "Notes", "text", ""),
            Param("prepared_by", "Prepared by", "text", "")), run_report_pack,
           demo_params={"period": "Demo mine, weeks 1-4"}),
]

BY_ID = {r.id: r for r in RECIPES}
