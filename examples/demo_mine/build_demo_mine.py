"""Synthetic demo mine: every MineGeo table for four weeks of open-pit and underground mining, then the whole chain.

One made-up gold vein (strikes north, dips 60 degrees east, Au with Ag) is drilled twice:

- resource drilling on a 25 m grid (81 holes, 170 m deep, inclined -60 degrees toward 270),
- grade-control (GC) drilling on a 5 m grid over the pit (315 vertical holes, 22 m deep).

Both sample the same "true" grade, so the resource and GC models differ only by drill spacing. From them the
script builds a resource block model and a GC block model (5 m blocks, ordinary kriging by domain), then four weeks
of mining:

- open pit: one 5 m bench a week, each week with its own surveyed surface; ore polygons per bench from the GC model;
- underground: an ore drive at 900 RL advancing 25 m a week, each week with its own face survey.

Production tables (truck movements, stockpile, mill feed, metallurgical balance) are filled into the MineGeo Excel
templates, and the chain is run: validate -> desurvey -> composite -> estimate -> polygons -> survey depletion ->
template checks -> stockpile ledger -> metallurgical balance -> F1 / F2 / F3 reconciliation. Results and a check
report go to ``results/``. Everything is synthetic (fixed seed); nothing comes from a real mine.

Run:  python examples/demo_mine/build_demo_mine.py
"""

from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from openpyxl import load_workbook
from shapely.geometry import box
from shapely.ops import unary_union

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))
from minegeo.blockmodel import composite, kriging, make_grid, parse_variogram  # noqa: E402
from minegeo.core.contract import validate  # noqa: E402
from minegeo.core.drillhole import add_xyz  # noqa: E402
from minegeo.production import metallurgical_balance, mill_stage, read_template, template_columns, write_template  # noqa: E402,E501
from minegeo.reconciliation import reconcile  # noqa: E402
from minegeo.stockpile import run_ledger  # noqa: E402
from minegeo.survey import deplete_between_surfaces, deplete_drive  # noqa: E402

DATA, RES = HERE / "data", HERE / "results"
CRS = "LOCAL:MINE_GRID"     # a local mine grid: the demo is not anywhere real
X0, Y0, TOPO = 10000.0, 50000.0, 1000.0
VEIN_X0, DIP = X0 + 60.0, np.radians(60.0)
PIT = (X0 + 30, Y0 + 50, X0 + 100, Y0 + 150)            # pit footprint (xmin, ymin, xmax, ymax)
BENCH, WEEKS = 5.0, 4
CUT_LG, CUT_HG = 1.0, 3.0
TRUCK_T = 90.0
DRIVE_RL, DRIVE_START_Y, ADVANCE = 900.0, Y0 + 42.5, 25.0      # start on a block-centre row
ELEMENTS = [("Au", "g/t"), ("Ag", "g/t")]
START = dt.date(2026, 1, 5)
rng = np.random.default_rng(11)


# --- the "true" deposit -----------------------------------------------------------------------------------------
def vein_distance(x, y, z):
    """Signed distance to the vein mid-plane (strike north, dip 60 E, outcrop at x = VEIN_X0)."""
    return (np.asarray(x) - VEIN_X0) * np.sin(DIP) + (np.asarray(z) - TOPO) * np.cos(DIP)


VEIN_HALF, HALO = 4.0, 9.0                               # vein 8 m true width, mineralised halo to 9 m
_f = np.random.default_rng(3)
_K = _f.normal(size=(40, 3))
_K = _K / np.linalg.norm(_K, axis=1, keepdims=True) * (2 * np.pi / _f.uniform(8, 30, 40))[:, None]
_PH = _f.uniform(0, 2 * np.pi, 40)


def patchiness(x, y, z):
    """Smooth random field (mean 0, sd ~1, ranges 8-30 m): grade patches that 25 m drilling cannot resolve."""
    p = np.column_stack([np.ravel(x), np.ravel(y), np.ravel(z)]) - [X0, Y0, TOPO]
    return (np.sqrt(2 / len(_PH)) * np.cos(p @ _K.T + _PH).sum(axis=1)).reshape(np.shape(x))


def true_au(x, y, z):
    d = np.abs(vein_distance(x, y, z))
    shoot = 1.0 + 0.5 * np.sin((np.asarray(y) - Y0) / 28.0)
    base = np.where(d < VEIN_HALF, 2.6 * shoot, np.where(d < HALO, 0.75, 0.05))
    return base * np.exp(PATCH_SD * patchiness(x, y, z) - PATCH_SD ** 2 / 2)   # mean-preserving lognormal patches


PATCH_SD = 0.6                       # 0.9 made 25 m resource drilling hit lucky high-grade patches (fixed 08/12/2026)


def domain_of(x, y, z):
    return np.where(np.abs(vein_distance(x, y, z)) < VEIN_HALF, "VEIN", "HOST")


def vein_x_at(z):
    return VEIN_X0 + (TOPO - z) / np.tan(DIP)


# --- drilling ---------------------------------------------------------------------------------------------------
def drill(prefix, xs, ys, depth, dip, azimuth, drift, hole_type):
    collars, surveys = [], []
    for i, x in enumerate(xs):
        for j, y in enumerate(ys):
            h = f"{prefix}{i:02d}{j:02d}"
            collars.append({"hole_id": h, "x": x, "y": y, "z": TOPO, "depth": depth, "crs": CRS, "azimuth": azimuth,
                            "dip": dip, "hole_type": hole_type, "dataset": "DEMO"})
            for d in np.arange(0, depth + 0.1, 30.0 if depth > 30 else depth):
                surveys.append({"hole_id": h, "depth": float(d), "azimuth": azimuth,
                                "dip": round(max(-90.0, dip + drift * d / 100.0), 2)})
    collar, survey = pd.DataFrame(collars), pd.DataFrame(surveys)
    iv = pd.DataFrame([{"hole_id": c["hole_id"], "from_m": float(f), "to_m": float(f + 1)}
                       for c in collars for f in np.arange(0, depth, 1.0)])
    iv, _ = add_xyz(iv, collar, survey)                    # sample positions from the desurveyed trace
    au = true_au(iv.x, iv.y, iv.z) * rng.lognormal(-0.45 ** 2 / 2, 0.45, len(iv))   # unbiased sampling error
    iv["sample_id"] = [f"{prefix}S{k + 1:06d}" for k in range(len(iv))]
    iv["domain"] = domain_of(iv.x, iv.y, iv.z)
    iv["Au_gpt"] = np.round(au, 3)
    iv["Ag_gpt"] = np.round(au * rng.uniform(4, 8, len(iv)), 2)
    miss = rng.random(len(iv)) < 0.015
    iv.loc[miss, ["Au_gpt", "Ag_gpt"]] = np.nan
    return collar, survey, iv.drop(columns=["x", "y", "z"])


def surface(week: int) -> pd.DataFrame:
    """Open-pit surface after ``week`` weeks: flat topography, pit floor lowered one bench a week."""
    g = np.arange(0, 200.01, 2.5)
    xx, yy = np.meshgrid(X0 + g, Y0 + g, indexing="ij")
    inside = (xx >= PIT[0]) & (xx <= PIT[2]) & (yy >= PIT[1]) & (yy <= PIT[3])
    zz = np.where(inside, TOPO - BENCH * week, TOPO)
    return pd.DataFrame({"x": xx.ravel(), "y": yy.ravel(), "z": zz.ravel()})


CROSSCUT = 15.0                                            # waste crosscut from the footwall before the ore drive


def drive_centreline(face: float) -> pd.DataFrame:
    """Drive centreline at floor level from chainage 0 to ``face``: a 15 m crosscut east through footwall waste,
    then the ore drive north along the vein at drive mid-height."""
    xv = vein_x_at(DRIVE_RL + 2.5)
    ch = np.unique(np.r_[np.arange(0, face + 0.01, 5.0), min(face, CROSSCUT)]) if face > 0 else np.array([0.0])
    x = np.where(ch <= CROSSCUT, xv - CROSSCUT + ch, xv)
    y = np.where(ch <= CROSSCUT, DRIVE_START_Y, DRIVE_START_Y + ch - CROSSCUT)
    return pd.DataFrame({"chainage": ch, "x": x, "y": y, "z": DRIVE_RL, "width": 5.0, "height": 5.0})


def classify(au):
    return np.where(au >= CUT_HG, "HG", np.where(au >= CUT_LG, "LG", "Waste"))


def tonnes(bm, mask):
    t = (bm.dx * bm.dy * bm.dz * bm.density)[mask]
    return float(t.sum())


def wavg(bm, mask, col):
    t = (bm.dx * bm.dy * bm.dz * bm.density)[mask]
    g = bm.loc[mask, col]
    ok = g.notna()
    return float((t[ok] * g[ok]).sum() / t[ok].sum()) if ok.any() and t[ok].sum() > 0 else np.nan


def fill(table, rows, path):
    write_template(table, path, elements=ELEMENTS)
    wb = load_workbook(path)
    ws, heads = wb["Data"], template_columns(table, ELEMENTS)
    for i, r in enumerate(rows, 2):
        for j, h in enumerate(heads, 1):
            v = r.get(h)
            if v is not None and not (isinstance(v, float) and np.isnan(v)):
                ws.cell(i, j, v)
    wb.save(path)


def main():
    DATA.mkdir(parents=True, exist_ok=True)
    RES.mkdir(parents=True, exist_ok=True)
    report = ["# Demo mine - MineGeo chain check", "",
              "Synthetic data only (fixed seed). Resource drilling 25 m, GC drilling 5 m, same true grade.", ""]
    checks = []

    # 1 drilling
    # resource holes drilled -60 to the west, across the east-dipping vein (near-vertical holes gave only 9 vein
    # composites in the pit area and a 1.5x metal overstatement)
    res_c, res_s, res_a = drill("RD", X0 + np.arange(0, 201, 25.0), Y0 + np.arange(0, 201, 25.0), 170.0, -60.0,
                                270.0, 0.5, "DD")
    gx = np.arange(PIT[0], PIT[2] + 0.1, 5.0)
    gy = np.arange(PIT[1], PIT[3] + 0.1, 5.0)
    gc_c, gc_s, gc_a = drill("GC", gx, gy, 22.0, -90.0, 0.0, 0.0, "RC")
    for name, df in {"resource_collar": res_c, "resource_survey": res_s, "resource_assay": res_a,
                     "gc_collar": gc_c, "gc_survey": gc_s, "gc_assay": gc_a}.items():
        df.to_csv(DATA / f"{name}.csv", index=False)
    for lab, c, s, a in (("resource", res_c, res_s, res_a), ("gc", gc_c, gc_s, gc_a)):
        for t, df, col in (("collar", c, None), ("survey", s, c), ("interval", a, c)):
            iss = validate(df, t, col)
            n_err = int((iss.level == "error").sum()) if len(iss) else 0
            checks.append((f"validate {lab} {t}", f"{len(df)} rows, {n_err} errors, {len(iss) - n_err} notes"))

    # 2 composite + coordinates
    comps = {}
    for lab, c, s, a in (("resource", res_c, res_s, res_a), ("gc", gc_c, gc_s, gc_a)):
        cp, ci = composite(a, 2.0)
        cp, _ = add_xyz(cp, c, s)
        cp.to_csv(RES / f"{lab}_composites.csv", index=False)
        comps[lab] = cp
        checks.append((f"composite {lab} (2 m, by domain)", f"{len(a)} samples -> {len(cp)} composites, "
                       f"{len(ci)} low-coverage notes"))

    # 3 block models
    grid = make_grid((X0, Y0, 840.0), (5.0, 5.0, 5.0), (40, 40, 32))
    grid["domain"] = domain_of(grid.x, grid.y, grid.z)
    grid["density"] = np.where(grid.domain == "VEIN", 2.7, 2.6)
    # ordinary kriging for both models; variograms follow the vein (strike north, dip 60 E: rake 60)
    # ranges shorter than the ~45 m shoot length, so one strong shoot is not spread along strike
    vg_res = parse_variogram("nugget=0.3; sph 0.7 35/30/10", azimuth=0.0, dip=0.0, rake=60.0)
    vg_gc = parse_variogram("nugget=0.3; sph 0.7 25/20/8", azimuth=0.0, dip=0.0, rake=60.0)
    bm_res = kriging(grid, comps["resource"], vg_res, search_factor=1.2, max_samples=16, min_samples=3)
    gc_zone = (grid.z >= TOPO - 25) & (grid.x.between(PIT[0] - 5, PIT[2] + 5)) & (grid.y.between(PIT[1] - 5, PIT[3] + 5))
    bm_gc = kriging(grid[gc_zone], comps["gc"], vg_gc, search_factor=1.5, max_samples=12, min_samples=3)
    for lab, bm in (("resource", bm_res), ("gc", bm_gc)):
        bm["class"] = classify(bm.Au_gpt.fillna(0))
        bm.drop(columns=["ix", "iy", "iz"]).to_csv(DATA / f"bm_{lab}.csv", index=False)
        iss = validate(bm, "block")
        checks.append((f"block model {lab}", f"{len(bm)} blocks, {int(bm.Au_gpt.notna().sum())} estimated, "
                       f"{int((iss.level == 'error').sum()) if len(iss) else 0} contract errors"))
    true_bm = grid.copy()
    true_bm["Au_gpt"] = true_au(grid.x, grid.y, grid.z)

    # 4 open pit: surveys, depletion, polygons
    surfaces = [surface(k) for k in range(WEEKS + 1)]
    for k, s in enumerate(surfaces):
        s.to_csv(DATA / f"op_survey_week{k}.csv", index=False)
    polys, op_week = [], []
    gc_key = bm_gc.set_index(["x", "y", "z"])
    for k in range(1, WEEKS + 1):
        m_res = deplete_between_surfaces(bm_res, surfaces[k - 1], surfaces[k])
        m_gc = deplete_between_surfaces(bm_gc, surfaces[k - 1], surfaces[k])
        bench_rl = TOPO - BENCH * k
        mined_gc = bm_gc[m_gc]
        for cls in ("HG", "LG"):
            cells = mined_gc[mined_gc["class"] == cls]
            if cells.empty:
                continue
            shapes = unary_union([box(r.x - 2.5, r.y - 2.5, r.x + 2.5, r.y + 2.5) for r in cells.itertuples()])
            geoms = list(shapes.geoms) if hasattr(shapes, "geoms") else [shapes]
            for n, g in enumerate(geoms, 1):
                inside = cells[[g.contains(box(r.x - 2, r.y - 2, r.x + 2, r.y + 2)) for r in cells.itertuples()]]
                t = float((inside.dx * inside.dy * inside.dz * inside.density).sum())
                polys.append({"polygon_id": f"ORE-W{k}-{cls}-{n:02d}", "bench": f"RL{bench_rl:.0f}",
                              "material_class": cls, "wkt": g.wkt, "crs": CRS, "status": "approved",
                              "approved_by": "Demo geologist", "week": k, "tonnes": round(t, 1),
                              "Au_gpt": round(float((inside.Au_gpt * inside.dx * inside.dy * inside.dz *
                                                     inside.density).sum() / t), 3) if t else np.nan,
                              "Ag_gpt": round(float((inside.Ag_gpt * inside.dx * inside.dy * inside.dz *
                                                     inside.density).sum() / t), 3) if t else np.nan})
        res_ore = m_res & (bm_res.Au_gpt >= CUT_LG)
        gc_ore = m_gc & (bm_gc.Au_gpt >= CUT_LG)
        true_ore = deplete_between_surfaces(true_bm, surfaces[k - 1], surfaces[k]) & (true_bm.Au_gpt >= CUT_LG)
        op_week.append({"week": k, "bench": f"RL{bench_rl:.0f}", "mined_t": tonnes(bm_res, m_res),
                        "res_ore_t": tonnes(bm_res, res_ore), "res_ore_Au": wavg(bm_res, res_ore, "Au_gpt"),
                        "res_ore_Ag": wavg(bm_res, res_ore, "Ag_gpt"),
                        "gc_ore_t": tonnes(bm_gc, gc_ore), "gc_ore_Au": wavg(bm_gc, gc_ore, "Au_gpt"),
                        "gc_ore_Ag": wavg(bm_gc, gc_ore, "Ag_gpt"),
                        "gc_hg_t": tonnes(bm_gc, gc_ore & (bm_gc["class"] == "HG")),
                        "gc_hg_Au": wavg(bm_gc, gc_ore & (bm_gc["class"] == "HG"), "Au_gpt"),
                        "gc_hg_Ag": wavg(bm_gc, gc_ore & (bm_gc["class"] == "HG"), "Ag_gpt"),
                        "gc_lg_t": tonnes(bm_gc, gc_ore & (bm_gc["class"] == "LG")),
                        "gc_lg_Au": wavg(bm_gc, gc_ore & (bm_gc["class"] == "LG"), "Au_gpt"),
                        "gc_lg_Ag": wavg(bm_gc, gc_ore & (bm_gc["class"] == "LG"), "Ag_gpt"),
                        "true_ore_t": tonnes(true_bm, true_ore), "true_ore_Au": wavg(true_bm, true_ore, "Au_gpt")})
    polygons = pd.DataFrame(polys)
    polygons.to_csv(DATA / "ore_polygons.csv", index=False)
    piss = validate(polygons, "polygon")
    checks.append(("ore polygons from GC model", f"{len(polygons)} polygons over {WEEKS} benches, "
                   f"{int((piss.level == 'error').sum()) if len(piss) else 0} contract errors"))
    opw = pd.DataFrame(op_week)

    # 5 underground drive: weekly face surveys, depletion
    ug_week = []
    for k in range(WEEKS + 1):
        drive_centreline(ADVANCE * k).to_csv(DATA / f"ug_survey_week{k}.csv", index=False)
    for k in range(1, WEEKS + 1):
        full = drive_centreline(ADVANCE * k)                      # this week's face survey
        m = deplete_drive(bm_res, full, ADVANCE * (k - 1), ADVANCE * k, 5.0, 5.0)
        ore = m & (bm_res.Au_gpt >= CUT_LG)
        ug_week.append({"week": k, "advance_m": ADVANCE, "face_chainage": ADVANCE * k, "blocks": int(m.sum()),
                        "dev_t": tonnes(bm_res, m), "ore_t": tonnes(bm_res, ore), "ore_Au": wavg(bm_res, ore, "Au_gpt"),
                        "ore_Ag": wavg(bm_res, ore, "Ag_gpt"), "waste_t": tonnes(bm_res, m & ~ore),
                        "design_t": ADVANCE * 5 * 5 * 2.7})
    ugw = pd.DataFrame(ug_week)
    ugw.to_csv(RES / "ug_development_weekly.csv", index=False)

    # 6 production tables (daily movements, stockpile, mill feed; weekly metallurgical balance)
    mv, sp, mill = [], [], []
    loss, dil, dil_grade = 0.03, 0.06, 0.25
    pending = reclaim_next = 0.0
    for _, w in opw.iterrows():
        k = int(w.week)
        days = [START + dt.timedelta(days=7 * (k - 1) + d) for d in range(7)]
        split = rng.dirichlet(np.ones(7) * 8)
        ug = ugw[ugw.week == k].iloc[0]
        for d, f in zip(days, split):
            for cls, dest_type, dest in (("HG", "Crusher", "CR01"), ("LG", "Stockpile", "SP-LG")):
                t_gc, au_gc, ag_gc = w[f"gc_{cls.lower()}_t"] * f, w[f"gc_{cls.lower()}_Au"], w[f"gc_{cls.lower()}_Ag"]
                if not t_gc or np.isnan(au_gc):
                    continue
                t_act = t_gc * (1 - loss) * (1 + dil)
                loads = max(1, round(t_act / TRUCK_T))
                au_act = (au_gc * (1 - loss) + dil_grade * dil) / ((1 - loss) * (1 + dil))
                mv.append({"date": d, "shift": "Day", "source_type": "Bench", "source_id": f"W{k}-{cls}",
                           "destination_type": dest_type, "destination_id": dest, "material_class": cls,
                           "loads": loads, "tonnes_basis": "Truck factor", "tonnes_dry": loads * TRUCK_T,
                           "truck_id": "Fleet A", "comment": f"polygons ORE-W{k}-{cls}-*",
                           "_au": au_act, "_ag": ag_gc * (1 - loss) / ((1 - loss) * (1 + dil))})
                if cls == "LG":
                    sp.append({"date": d, "stockpile_id": "SP-LG", "movement": "IN", "counterpart_id": f"W{k}-LG",
                               "material_class": "LG", "tonnes_dry": loads * TRUCK_T, "Au_gpt": round(au_act, 3),
                               "Ag_gpt": round(ag_gc / (1 + dil), 3)})
                    reclaim_next = loads * TRUCK_T             # the next day the plant takes what came in today
            waste_t = (w.mined_t - w.gc_ore_t) * f
            loads = round(waste_t / TRUCK_T)
            mv.append({"date": d, "shift": "Day", "source_type": "Bench", "source_id": f"W{k}-Waste",
                       "destination_type": "Waste dump", "destination_id": "WD-1", "material_class": "Waste",
                       "loads": loads, "tonnes_basis": "Truck factor", "tonnes_dry": loads * TRUCK_T,
                       "truck_id": "Fleet B"})
            ug_t = ug.ore_t * f
            if ug_t > 0:
                mv.append({"date": d, "shift": "Night", "source_type": "Development", "source_id": "DRV900",
                           "destination_type": "Crusher", "destination_id": "CR01", "material_class": "HG",
                           "loads": max(1, round(ug_t / 30)), "tonnes_basis": "Truck factor",
                           "tonnes_dry": max(1, round(ug_t / 30)) * 30.0, "truck_id": "UG truck",
                           "_au": ug.ore_Au, "_ag": ug.ore_Ag})
            if ug.waste_t * f > 0:
                mv.append({"date": d, "shift": "Night", "source_type": "Development", "source_id": "DRV900",
                           "destination_type": "Waste dump", "destination_id": "WD-UG", "material_class": "Waste",
                           "loads": max(1, round(ug.waste_t * f / 30)), "tonnes_basis": "Truck factor",
                           "tonnes_dry": max(1, round(ug.waste_t * f / 30)) * 30.0, "truck_id": "UG truck"})
            if pending:
                sp.append({"date": d, "stockpile_id": "SP-LG", "movement": "OUT", "counterpart_id": "CR01",
                           "material_class": "LG", "tonnes_dry": pending})
            pending = reclaim_next
            reclaim_next = 0.0
        sp.append({"date": days[-1], "stockpile_id": "SP-LG", "movement": "SURVEY", "volume_m3": np.nan,
                   "density_t_m3": 2.0, "_survey_week": k})
    mvdf = pd.DataFrame(mv)

    # stockpile: survey volumes from the running ledger (+/- 2 %), then the official ledger from the template
    spdf = pd.DataFrame(sp)
    tmp = spdf[spdf.movement != "SURVEY"].copy()
    tmp["row"] = range(len(tmp))
    tmp["date"] = pd.to_datetime(tmp["date"])
    led_tmp, _ = run_ledger(tmp)
    for i, r in spdf[spdf.movement == "SURVEY"].iterrows():
        bal = led_tmp[pd.to_datetime(led_tmp.date) <= pd.Timestamp(r.date)].balance_t.iloc[-1]
        spdf.at[i, "volume_m3"] = round(bal * rng.normal(1.0, 0.02) / 2.0, 1)
    spdf = spdf.drop(columns=["_survey_week"])

    # mill feed: OP HG direct + UG ore + SP-LG reclaim at the ledger grade; head grade 3 % low, moisture 4 %
    reclaim_grade = led_tmp[led_tmp.movement == "OUT"].set_index(pd.to_datetime(led_tmp[led_tmp.movement == "OUT"].date))
    for d, g in mvdf[mvdf.destination_id == "CR01"].groupby("date"):
        for src, part in (("OP", g[g.source_type == "Bench"]), ("UG", g[g.source_type == "Development"])):
            if part.empty:
                continue
            t = part.tonnes_dry.sum()
            au = (part.tonnes_dry * part._au).sum() / t
            ag = (part.tonnes_dry * part._ag).sum() / t
            mill.append({"date": d, "shift": "Day", "feed_source": src, "tonnes_wet": round(t / 0.96, 1),
                         "moisture_pct": 4.0, "operating_hours": 22.0, "sample_id": f"HF-{d:%m%d}-{src}",
                         "Au_gpt": round(au * 0.97 * rng.lognormal(0, 0.03), 3),
                         "Ag_gpt": round(ag * 0.98 * rng.lognormal(0, 0.03), 3)})
        if pd.Timestamp(d) in reclaim_grade.index:
            r = reclaim_grade.loc[pd.Timestamp(d)]
            mill.append({"date": d, "shift": "Night", "feed_source": "SP-LG", "tonnes_dry": float(-r.change_t),
                         "operating_hours": 6.0, "sample_id": f"HF-{d:%m%d}-SP",
                         "Au_gpt": round(float(r.Au_gpt_applied) * 0.97, 3),
                         "Ag_gpt": round(float(r.Ag_gpt_applied) * 0.98, 3)})
    mfdf = pd.DataFrame(mill)

    # metallurgical balance per week: 3 % mass pull to concentrate, Au 90 %, Ag 80 % recovery, tails +-1 %
    mb = []
    mfdf["tonnes_dry_calc"] = mfdf.tonnes_dry.fillna(mfdf.tonnes_wet * (1 - mfdf.moisture_pct / 100))
    for k in range(1, WEEKS + 1):
        s, e = START + dt.timedelta(days=7 * (k - 1)), START + dt.timedelta(days=7 * k - 1)
        g = mfdf[(mfdf.date >= s) & (mfdf.date <= e)]
        t = g.tonnes_dry_calc.sum()
        au, ag = (g.tonnes_dry_calc * g.Au_gpt).sum() / t, (g.tonnes_dry_calc * g.Ag_gpt).sum() / t
        ct = 0.03 * t
        mb += [{"period_start": s, "period_end": e, "stream": "Feed", "tonnes_dry": round(t, 1), "Au_gpt": round(au, 3),
                "Ag_gpt": round(ag, 2), "source_document": f"Demo plant report week {k}"},
               {"period_start": s, "period_end": e, "stream": "Concentrate", "product": "Au-Ag concentrate",
                "tonnes_dry": round(ct, 1), "Au_gpt": round(au * t * 0.90 / ct, 2), "Ag_gpt": round(ag * t * 0.80 / ct, 1),
                "source_document": f"Demo plant report week {k}"},
               {"period_start": s, "period_end": e, "stream": "Tailings", "tonnes_dry": round(t - ct, 1),
                "Au_gpt": round(au * t * 0.10 / (t - ct) * rng.normal(1, 0.01), 3),
                "Ag_gpt": round(ag * t * 0.20 / (t - ct) * rng.normal(1, 0.01), 3),
                "source_document": f"Demo plant report week {k}"}]

    fill("movements", mvdf.drop(columns=["_au", "_ag"]).to_dict("records"), DATA / "demo_movements.xlsx")
    fill("stockpile", spdf.to_dict("records"), DATA / "demo_stockpile.xlsx")
    fill("mill_feed", mfdf.drop(columns=["tonnes_dry_calc"]).to_dict("records"), DATA / "demo_mill_feed.xlsx")
    fill("met_balance", mb, DATA / "demo_met_balance.xlsx")

    # 7 template checks, stockpile ledger, metallurgical balance
    chk = {t: read_template(DATA / f"demo_{t}.xlsx") for t in ("movements", "stockpile", "mill_feed", "met_balance")}
    for t, c in chk.items():
        lv = c.issues.level.value_counts().to_dict() if len(c.issues) else {}
        checks.append((f"template check {t}", f"{len(c.data)} rows, {len(c.ready)} ready, {len(c.held)} held, "
                       f"issues {lv or 'none'}"))
    ledger, lissues = run_ledger(chk["stockpile"].ready)
    ledger.to_csv(RES / "stockpile_ledger.csv", index=False)
    bal, bissues = metallurgical_balance(chk["met_balance"].ready)
    bal.to_csv(RES / "met_balance_recovery.csv", index=False)
    checks.append(("stockpile ledger SP-LG", f"{len(ledger)} movements, end balance "
                   f"{ledger.balance_t.iloc[-1]:,.0f} t at {ledger.Au_gpt_balance.iloc[-1]:.2f} g/t Au, "
                   f"{len(lissues)} warnings"))
    rec = bal[(bal.element == "Au") & (bal.stream == "Concentrate")].recovery_pct
    checks.append(("metallurgical balance", f"Au recovery {rec.min():.1f}-{rec.max():.1f} %, "
                   f"{len(bissues)} balance warnings"))

    # 8 reconciliation (open pit): resource model, GC model, mined, mill
    mvr = mvdf[(mvdf.source_type == "Bench") & (mvdf.material_class != "Waste")].copy()
    mvr["week"] = [int(s.split("-")[0][1:]) for s in mvr.source_id]
    stages = []
    for _, w in opw.iterrows():
        k = int(w.week)
        stages += [{"period": f"W{k}", "stage": "resource_model", "dry_t": w.res_ore_t, "Au_gpt": w.res_ore_Au,
                    "Ag_gpt": w.res_ore_Ag},
                   {"period": f"W{k}", "stage": "gc_model", "dry_t": w.gc_ore_t, "Au_gpt": w.gc_ore_Au,
                    "Ag_gpt": w.gc_ore_Ag},
                   {"period": f"W{k}", "stage": "true_grade", "dry_t": w.true_ore_t, "Au_gpt": w.true_ore_Au,
                    "Ag_gpt": np.nan}]
        m = mvr[mvr.week == k]
        stages.append({"period": f"W{k}", "stage": "mined", "dry_t": m.tonnes_dry.sum(),
                       "Au_gpt": (m.tonnes_dry * m._au).sum() / m.tonnes_dry.sum(),
                       "Ag_gpt": (m.tonnes_dry * m._ag).sum() / m.tonnes_dry.sum()})
    mill_rows = mill_stage(chk["mill_feed"].ready, freq="W-SUN")
    feed = chk["mill_feed"].ready
    op_mask = feed.feed_source.isin(["OP", "SP-LG"]).to_numpy()
    mill_rows = mill_rows[op_mask].copy()
    weeks = {p: f"W{i + 1}" for i, p in enumerate(sorted(mill_rows.period.unique()))}
    mill_rows["period"] = mill_rows.period.map(weeks)
    st = pd.concat([pd.DataFrame(stages), mill_rows], ignore_index=True)
    st.to_csv(RES / "recon_stages.csv", index=False)
    rc = reconcile(st, {"Au_gpt": "g/t", "Ag_gpt": "g/t"},
                   {"F1": ("gc_model", "resource_model"), "F2": ("mill", "gc_model"), "F3": ("mill", "resource_model"),
                    "MCF": ("mined", "gc_model"), "GC_vs_true": ("gc_model", "true_grade"),
                    "RES_vs_true": ("resource_model", "true_grade")})
    rc.to_csv(RES / "recon_factors.csv", index=False)

    # report
    report += ["## Checks", "", "| Step | Result |", "|---|---|"] + [f"| {a} | {b} |" for a, b in checks] + [""]
    report += ["## Open pit by week (ore = Au >= 1 g/t)", "",
               "| Week | Bench | Mined t | Resource ore t | Res Au g/t | GC ore t | GC Au g/t | True ore t | True Au g/t |",
               "|---|---|---|---|---|---|---|---|---|"]
    for _, w in opw.iterrows():
        report.append(f"| {int(w.week)} | {w.bench} | {w.mined_t:,.0f} | {w.res_ore_t:,.0f} | {w.res_ore_Au:.2f} | "
                      f"{w.gc_ore_t:,.0f} | {w.gc_ore_Au:.2f} | {w.true_ore_t:,.0f} | {w.true_ore_Au:.2f} |")
    report += ["", "## Underground ore drive (900 RL) by week", "",
               "| Week | Face chainage m | Development t (blocks) | Design t | Ore t | Ore Au g/t | Waste t |",
               "|---|---|---|---|---|---|---|"]
    for _, u in ugw.iterrows():
        report.append(f"| {int(u.week)} | {u.face_chainage:.0f} | {u.dev_t:,.0f} | {u.design_t:,.0f} | {u.ore_t:,.0f} | "
                      f"{u.ore_Au:.2f} | {u.waste_t:,.0f} |")
    report += ["", "## Reconciliation factors (Au, open pit)", "", "| Week | Factor | Tonnage | Grade | Metal |",
               "|---|---|---|---|---|"]
    for _, r in rc[(rc.grade == "Au_gpt")].iterrows():
        report.append(f"| {r.period} | {r.factor} | {r.tonnage_factor:.3f} | {r.grade_factor:.3f} | {r.metal_factor:.3f} |")
    report += ["", "## Files", "", "data/: drilling (resource 25 m, GC 5 m), block models, ore polygons, weekly open-pit "
               "surfaces (op_survey_week0-4) and drive face surveys (ug_survey_week0-4), filled production templates.",
               "results/: composites, stockpile ledger, recoveries, reconciliation stages and factors, UG development."]
    (RES / "demo_mine_check.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    print("\n".join(report))


if __name__ == "__main__":
    main()
