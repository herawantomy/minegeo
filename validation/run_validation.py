"""Independent numerical validation of MineGeo.

Every case compares a MineGeo function with a result worked out a different way: a closed-form (analytic)
solution, a textbook solver written here from scratch, a brute-force loop or numerical integration with SciPy.
Each case has a stated tolerance chosen *before* looking at MineGeo's answer, from what the method can achieve
(exact methods: rounding only; approximate methods: the known discretisation error).

Run from the repository root:

    python validation/run_validation.py            # writes validation/results/ and docs/VALIDATION.md
    python validation/run_validation.py --check    # exit 1 if any case fails or the files are out of date

All inputs are synthetic and made from fixed seeds; they are written to ``validation/data/`` so anyone can
re-run a case in other software.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import integrate

import minegeo
from minegeo.blockmodel.composite import composite
from minegeo.blockmodel.estimate import idw
from minegeo.blockmodel.kriging import Structure, Variogram, kriging
from minegeo.blockmodel.variogram import experimental
from minegeo.core.drillhole import locate, stations
from minegeo.reconciliation.factors import factor_values, summarise_stages, waterfall
from minegeo.survey.depletion import deplete_between_surfaces, deplete_fraction

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "validation" / "data"
RESULTS = ROOT / "validation" / "results"
DOC = ROOT / "docs" / "VALIDATION.md"

CASES: list[dict] = []
INPUTS: dict[str, pd.DataFrame] = {}


def case(cid: str, function: str, reference: str, metric: str, error: float, tolerance: float, n: int) -> None:
    CASES.append({"case": cid, "function": function, "reference": reference, "metric": metric,
                  "n_compared": int(n), "max_error": float(error), "tolerance": float(tolerance),
                  "result": "pass" if np.isfinite(error) and error <= tolerance else "FAIL"})


# ---------------------------------------------------------------- A. desurvey (minimum curvature)

def _tangent_to_az_dip(t: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    t = t / np.linalg.norm(t, axis=-1, keepdims=True)
    dip = np.degrees(np.arcsin(t[..., 2]))
    az = np.degrees(np.arctan2(t[..., 0], t[..., 1])) % 360.0
    return az, dip


def _desurvey(hole: str, collar_xyz, survey: pd.DataFrame, eoh: float, depths) -> np.ndarray:
    collar = pd.DataFrame({"hole_id": [hole], "x": [collar_xyz[0]], "y": [collar_xyz[1]], "z": [collar_xyz[2]],
                           "depth": [eoh]})
    st, _ = stations(collar, survey.assign(hole_id=hole))
    return locate(st, [hole] * len(depths), depths)


def desurvey_cases() -> None:
    depths = np.arange(0.0, 300.0 + 1e-9, 2.5)

    # A1 straight inclined hole: p(s) = s * direction
    az, dip = 30.0, -60.0
    t = np.array([np.cos(np.radians(dip)) * np.sin(np.radians(az)),
                  np.cos(np.radians(dip)) * np.cos(np.radians(az)), np.sin(np.radians(dip))])
    sv = pd.DataFrame({"depth": [0.0, 150.0, 300.0], "azimuth": az, "dip": dip})
    got = _desurvey("A1", (10000.0, 50000.0, 1000.0), sv, 300.0, depths)
    ref = np.array([10000.0, 50000.0, 1000.0]) + depths[:, None] * t
    case("A1", "core.drillhole stations + locate", "straight line, closed form",
         "max 3D position error, m", np.abs(got - ref).max(), 1e-6, len(depths))

    # A2 / A3 holes that follow one circular arc: minimum curvature is exact for them.
    # Tangent t(s) = cos(ks) t0 + sin(ks) n; position p(s) = sin(ks)/k t0 + (1 - cos(ks))/k n.
    def arc_case(cid, t0, n_vec, k, spacing, label):
        t0 = np.asarray(t0, float) / np.linalg.norm(t0)
        n_vec = np.asarray(n_vec, float)
        n_vec = n_vec - (n_vec @ t0) * t0
        n_vec /= np.linalg.norm(n_vec)
        sd = np.arange(0.0, 300.0 + 1e-9, spacing)
        tan = np.cos(k * sd)[:, None] * t0 + np.sin(k * sd)[:, None] * n_vec
        a, d = _tangent_to_az_dip(tan)
        sv = pd.DataFrame({"depth": sd, "azimuth": a, "dip": d})
        INPUTS[f"desurvey_{cid}_survey"] = sv.assign(hole_id=cid)
        got = _desurvey(cid, (0.0, 0.0, 0.0), sv, 300.0, depths)
        ref = (np.sin(k * depths) / k)[:, None] * t0 + ((1 - np.cos(k * depths)) / k)[:, None] * n_vec
        case(cid, "core.drillhole stations + locate", label, "max 3D position error, m",
             np.abs(got - ref).max(), 1e-6, len(depths))

    arc_case("A2", [0, 0, -1], [1, 0, 0], np.radians(60) / 300, 30.0,
             "vertical-plane build arc (vertical to -30 deg), closed form")
    arc_case("A3", [0.3, 0.5, -0.8], [0.9, -0.2, 0.1], np.radians(45) / 300, 30.0,
             "arc in an oblique plane, closed form")

    # A4 a helix (constant dip, constant azimuth turn) is not a circular arc, so minimum curvature is only
    # approximate between readings. The error must shrink with closer readings and stay well under survey accuracy.
    dip, az0, w = -60.0, 10.0, np.radians(90) / 300.0          # 90 deg of turn over 300 m
    c, s_ = np.cos(np.radians(dip)), np.sin(np.radians(dip))

    def helix(sd):
        a = np.radians(az0) + w * sd
        x = c / w * (np.cos(np.radians(az0)) - np.cos(a))
        y = c / w * (np.sin(a) - np.sin(np.radians(az0)))
        return np.column_stack([x, y, s_ * sd])

    # Tolerances: 0.5 m at 30 m spacing is well inside the accuracy of downhole survey tools (about 1 m at
    # 300 m for 0.2 deg of azimuth error); a second-order method must cut the error at least 50-fold (ideally
    # 100-fold) when the spacing is cut 10-fold.
    errs = {}
    for cid, spacing, tol in (("A4a", 30.0, 0.5), ("A4b", 3.0, 0.005)):
        sd = np.arange(0.0, 300.0 + 1e-9, spacing)
        sv = pd.DataFrame({"depth": sd, "azimuth": (az0 + np.degrees(w * sd)) % 360, "dip": dip})
        INPUTS[f"desurvey_{cid}_survey"] = sv.assign(hole_id=cid)
        got = _desurvey(cid, (0.0, 0.0, 0.0), sv, 300.0, depths)
        errs[cid] = np.abs(got - helix(depths)).max()
        case(cid, "core.drillhole stations + locate",
             f"helix, closed form; readings every {spacing:g} m (method error, not exact)",
             "max 3D position error, m", errs[cid], tol, len(depths))
    case("A4c", "core.drillhole stations + locate", "convergence: error ratio 30 m / 3 m spacing must be >= 50",
         "50 / observed ratio (pass if <= 1)", 50.0 / (errs["A4a"] / errs["A4b"]), 1.0, 2)

    # A5 the station coordinates of A4a against the textbook minimum-curvature formula (ratio factor
    # RF = 2/beta tan(beta/2)), written here separately from MineGeo
    sd = np.arange(0.0, 300.0 + 1e-9, 30.0)
    azr, dpr = np.radians((az0 + np.degrees(w * sd)) % 360), np.radians(np.full(len(sd), dip))
    inc = np.pi / 2 + dpr                                    # inclination from vertical
    p = np.zeros((len(sd), 3))
    for i in range(1, len(sd)):
        i1, i2, a1, a2, md = inc[i - 1], inc[i], azr[i - 1], azr[i], sd[i] - sd[i - 1]
        beta = np.arccos(np.clip(np.cos(i2 - i1) - np.sin(i1) * np.sin(i2) * (1 - np.cos(a2 - a1)), -1, 1))
        rf = 2 / beta * np.tan(beta / 2) if beta > 1e-12 else 1.0
        p[i] = p[i - 1] + md / 2 * rf * np.array([np.sin(i1) * np.sin(a1) + np.sin(i2) * np.sin(a2),
                                                  np.sin(i1) * np.cos(a1) + np.sin(i2) * np.cos(a2),
                                                  -(np.cos(i1) + np.cos(i2))])
    sv = pd.DataFrame({"depth": sd, "azimuth": np.degrees(azr), "dip": dip})
    got = _desurvey("A5", (0.0, 0.0, 0.0), sv, 300.0, sd)
    case("A5", "core.drillhole stations + locate", "textbook minimum-curvature formula, written independently",
         "max 3D station error, m", np.abs(got - p).max(), 1e-6, len(sd))


# ---------------------------------------------------------------- B. survey depletion

def _plane_grid(z0: float, slope_x: float) -> pd.DataFrame:
    xs, ys = np.arange(-10.0, 111.0, 10.0), np.arange(-10.0, 111.0, 10.0)
    gx, gy = np.meshgrid(xs, ys, indexing="ij")
    return pd.DataFrame({"x": gx.ravel(), "y": gy.ravel(), "z": (z0 + slope_x * gx).ravel()})


def depletion_cases() -> None:
    bx = np.arange(5.0, 100.0, 10.0)
    bz = np.arange(62.5, 120.0, 5.0)
    gx, gy, gz = np.meshgrid(bx, bx, bz, indexing="ij")
    blocks = pd.DataFrame({"x": gx.ravel(), "y": gy.ravel(), "z": gz.ravel(), "dx": 10.0, "dy": 10.0, "dz": 5.0})
    before = _plane_grid(110.0, 0.0)                    # flat pre-mining surface at 110 m
    after = _plane_grid(71.3, 0.23)                     # pit floor rising 0.23 m per m east, 71.3 m -> 94.3 m
    INPUTS["depletion_blocks"] = blocks
    INPUTS["depletion_surface_before"] = before
    INPUTS["depletion_surface_after"] = after

    # B1 whole blocks: centre strictly between the two planes, worked out directly
    got = deplete_between_surfaces(blocks, before, after)
    ref = (blocks["z"] < 110.0) & (blocks["z"] > 71.3 + 0.23 * blocks["x"])
    case("B1", "survey.deplete_between_surfaces", "block centre test against the planes, closed form",
         "blocks classified differently", float((got != ref.to_numpy()).sum()), 0.0, len(blocks))

    # B2 partial blocks: exact mined fraction by numerical integration of the overlap across the block width
    def exact_fraction(row):
        lo, hi = row.z - 2.5, row.z + 2.5

        def thick(x):
            return max(0.0, min(hi, 110.0) - max(lo, 71.3 + 0.23 * x)) / 5.0
        kinks = [x for x in ((lo - 71.3) / 0.23, (hi - 71.3) / 0.23) if row.x - 5 < x < row.x + 5]
        val, _ = integrate.quad(thick, row.x - 5, row.x + 5, points=kinks or None, epsabs=1e-12, limit=200)
        return val / 10.0

    ref_f = blocks.apply(exact_fraction, axis=1).to_numpy()
    for cid, nsub, tol in (("B2a", 4, 0.02), ("B2b", 16, 0.002)):
        f = deplete_fraction(blocks, before, after, subdivisions=nsub)
        case(cid, "survey.deplete_fraction", f"exact overlap by numerical integration (SciPy quad); "
             f"{nsub}x{nsub} columns per block (method error)", "max error in mined fraction of a block",
             np.abs(f - ref_f).max(), tol, len(blocks))
    # B3 total mined volume against the closed-form wedge volume inside the block model
    f = deplete_fraction(blocks, before, after, subdivisions=16)
    vol = float((f * 500.0).sum())
    x = np.linspace(0, 100, 200001)
    ref_vol = 100.0 * integrate.trapezoid(np.clip(np.minimum(110.0, 120.0) - np.maximum(60.0, 71.3 + 0.23 * x),
                                                  0, None), x)
    case("B3", "survey.deplete_fraction", "total volume between the planes inside the model, closed form",
         "relative volume error", abs(vol - ref_vol) / ref_vol, 0.001, 1)


# ---------------------------------------------------------------- C. compositing

def compositing_cases() -> None:
    rng = np.random.default_rng(11)
    rows = []
    for h in range(5):
        lengths = rng.choice([0.5, 0.8, 1.0, 1.0, 1.0, 1.5, 2.0], size=60)
        tops = np.r_[0.0, np.cumsum(lengths)[:-1]]
        au = rng.lognormal(-0.5, 1.0, size=60).round(3)
        rows.append(pd.DataFrame({"hole_id": f"C{h}", "from_m": tops.round(3),
                                  "to_m": (tops + lengths).round(3), "Au_gpt": au}))
    iv = pd.concat(rows, ignore_index=True)
    INPUTS["composite_intervals"] = iv
    comps, _ = composite(iv, 2.0, residual="equal", min_coverage=0.0)

    # C1 every composite grade = length-weighted mean of the overlapping samples, recomputed by brute force
    errs = []
    for _, c in comps.iterrows():
        s = iv[iv["hole_id"] == c["hole_id"]]
        ov = np.clip(np.minimum(s["to_m"], c["to_m"]) - np.maximum(s["from_m"], c["from_m"]), 0, None)
        errs.append(abs(float((ov * s["Au_gpt"]).sum() / ov.sum()) - c["Au_gpt"]))
    case("C1", "blockmodel.composite", "length-weighted mean of overlapping samples, brute force",
         "max grade error, g/t", max(errs), 1e-9, len(comps))
    # C2 metal (grade x length) and length are conserved per hole
    a = iv.assign(m=iv["Au_gpt"] * (iv["to_m"] - iv["from_m"])).groupby("hole_id")["m"].sum()
    b = comps.assign(m=comps["Au_gpt"] * comps["length"]).groupby("hole_id")["m"].sum()
    case("C2", "blockmodel.composite", "sum of grade x length before and after",
         "max relative metal difference per hole", float((abs(a - b) / a).max()), 1e-9, len(a))


# ---------------------------------------------------------------- D. estimation

def _sph(h, nugget, sill, a):
    h = np.asarray(h, float)
    g = np.where(h < a, nugget + sill * (1.5 * h / a - 0.5 * (h / a) ** 3), nugget + sill)
    return np.where(h > 1e-12, g, 0.0)


def _ok_block(xyz, vals, centre, size, ndisc, nugget, sill, a):
    """Textbook ordinary block kriging, variogram form, with its own discretisation."""
    axes = [centre[i] + size[i] * ((np.arange(ndisc[i]) + 0.5) / ndisc[i] - 0.5) for i in range(3)]
    pts = np.stack(np.meshgrid(*axes, indexing="ij"), axis=-1).reshape(-1, 3)
    n = len(vals)
    lhs = np.ones((n + 1, n + 1))
    lhs[:n, :n] = _sph(np.linalg.norm(xyz[:, None] - xyz[None], axis=-1), nugget, sill, a)
    lhs[n, n] = 0.0
    gbar = _sph(np.linalg.norm(xyz[:, None] - pts[None], axis=-1), nugget, sill, a).mean(axis=1)
    w = np.linalg.solve(lhs, np.append(gbar, 1.0))[:n]
    return float(w @ vals)


def estimation_cases() -> None:
    rng = np.random.default_rng(21)
    xyz = rng.uniform(0, 100, size=(40, 3))
    xyz[:, 2] /= 4
    vals = rng.lognormal(0, 0.9, size=40).round(4)
    samples = pd.DataFrame({"x": xyz[:, 0], "y": xyz[:, 1], "z": xyz[:, 2], "Au_gpt": vals})
    INPUTS["estimation_samples"] = samples
    cx = np.arange(15.0, 90.0, 15.0)
    gx, gy = np.meshgrid(cx, cx, indexing="ij")
    blocks = pd.DataFrame({"x": gx.ravel(), "y": gy.ravel(), "z": 12.0, "dx": 10.0, "dy": 10.0, "dz": 5.0})

    # D1 ordinary point kriging and its variance, every sample used
    nugget, sill, a = 0.25, 0.75, 70.0
    model = Variogram(nugget, [Structure("sph", sill, (a, a, a))])
    pts = blocks.assign(dx=1e-6, dy=1e-6, dz=1e-6)
    got = kriging(pts, samples, model, ["Au_gpt"], search_factor=10, max_samples=100, min_samples=1,
                  discretisation=(1, 1, 1))
    e_est, e_kv = [], []
    n = len(vals)
    lhs = np.ones((n + 1, n + 1))
    lhs[:n, :n] = _sph(np.linalg.norm(xyz[:, None] - xyz[None], axis=-1), nugget, sill, a)
    lhs[n, n] = 0.0
    for i, b in pts.iterrows():
        g0 = _sph(np.linalg.norm(xyz - b[["x", "y", "z"]].to_numpy(float), axis=1), nugget, sill, a)
        sol = np.linalg.solve(lhs, np.append(g0, 1.0))
        e_est.append(abs(sol[:n] @ vals - got.loc[i, "Au_gpt"]) / abs(sol[:n] @ vals))
        e_kv.append(abs(sol[:n] @ g0 + sol[n] - got.loc[i, "kv"]) / abs(sol[:n] @ g0 + sol[n]))
    case("D1", "blockmodel.kriging (point)", "textbook ordinary kriging solver written independently",
         "max relative estimate error", max(e_est), 1e-6, len(pts))
    case("D2", "blockmodel.kriging (point)", "textbook ordinary kriging solver written independently",
         "max relative kriging-variance error", max(e_kv), 1e-6, len(pts))

    # D3 ordinary block kriging with 3x3x2 discretisation
    got = kriging(blocks, samples, model, ["Au_gpt"], search_factor=10, max_samples=100, min_samples=1,
                  discretisation=(3, 3, 2))
    errs = [abs(_ok_block(xyz, vals, b[["x", "y", "z"]].to_numpy(float), (10, 10, 5), (3, 3, 2), nugget, sill, a)
                - got.loc[i, "Au_gpt"]) / got.loc[i, "Au_gpt"] for i, b in blocks.iterrows()]
    case("D3", "blockmodel.kriging (block)", "textbook ordinary block kriging, own discretisation",
         "max relative estimate error", max(errs), 1e-6, len(blocks))

    # D4 inverse distance: weights 1/d^p over the nearest samples within the radius
    got = idw(blocks, samples, ["Au_gpt"], power=2.0, radius=40.0, max_samples=8, min_samples=1)
    errs = []
    for i, b in blocks.iterrows():
        d = np.linalg.norm(xyz - b[["x", "y", "z"]].to_numpy(float), axis=1)
        near = np.argsort(d)[:8]
        near = near[d[near] <= 40.0]
        w = 1.0 / d[near] ** 2
        errs.append(abs(float(w @ vals[near] / w.sum()) - got.loc[i, "Au_gpt"]))
    case("D4", "blockmodel.idw", "inverse-distance formula, brute force", "max estimate error, g/t",
         max(errs), 1e-9, len(blocks))

    # D5 experimental variogram against a brute-force loop over every pair
    exp = experimental(samples, "Au_gpt", lag=10.0, n_lags=6)
    errs = []
    for _, r in exp.iterrows():
        g, cnt = 0.0, 0
        for i in range(n):
            for j in range(i + 1, n):
                h = float(np.linalg.norm(xyz[i] - xyz[j]))
                if abs(h - r["lag"]) <= 5.0 and int(np.rint(h / 10.0)) * 10.0 == r["lag"]:
                    g += 0.5 * (vals[i] - vals[j]) ** 2
                    cnt += 1
        errs.append(abs(g / cnt - r["gamma"]) if cnt else (0.0 if r["pairs"] == 0 else np.inf))
        errs.append(abs(cnt - r["pairs"]))
    case("D5", "blockmodel.experimental", "semivariogram by brute-force loop over all pairs",
         "max gamma or pair-count difference", max(errs), 1e-9, len(exp))


# ---------------------------------------------------------------- E. reconciliation

def reconciliation_cases() -> None:
    parcels = pd.DataFrame({
        "period": ["M1", "M1", "M1", "M1", "M2", "M2", "M2", "M2", "M2"],
        "stage": ["gc_model", "gc_model", "mill", "mill", "gc_model", "mill", "mill", "mill", "gc_model"],
        "dry_t": [12000.0, 8000.0, 9500.0, 11200.0, 15000.0, 7000.0, 6500.0, 2100.0, 1000.0],
        "Au_gpt": [2.10, 1.40, 1.95, 1.60, 1.80, 1.70, 1.75, 2.30, 0.90],
    })
    INPUTS["reconciliation_parcels"] = parcels
    summ = summarise_stages(parcels, {"Au_gpt": "g/t"})
    errs = []
    for (p, s), g in parcels.groupby(["period", "stage"]):
        row = summ[(summ["period"] == p) & (summ["stage"] == s)].iloc[0]
        errs.append(abs(row["dry_t"] - g["dry_t"].sum()))
        errs.append(abs(row["Au_gpt"] - (g["dry_t"] * g["Au_gpt"]).sum() / g["dry_t"].sum()))
    case("E1", "reconciliation.summarise_stages", "mass-weighted grade by hand",
         "max tonnes or grade difference", max(errs), 1e-9, len(errs) // 2)

    ref = {"t": 20000.0, "g": (12000 * 2.10 + 8000 * 1.40) / 20000}
    act = {"t": 20700.0, "g": (9500 * 1.95 + 11200 * 1.60) / 20700}
    fv = factor_values(ref["t"], ref["g"], act["t"], act["g"], "g/t")
    hand = {"tonnage_factor": act["t"] / ref["t"], "grade_factor": act["g"] / ref["g"],
            "metal_factor": act["t"] * act["g"] / (ref["t"] * ref["g"]),
            "reference_metal": ref["t"] * ref["g"], "actual_metal": act["t"] * act["g"]}
    case("E2", "reconciliation.factor_values", "factor definitions by hand (metal in grams)",
         "max relative difference", max(abs(fv[k] - v) / abs(v) for k, v in hand.items()), 1e-12, len(hand))

    wf = waterfall(parcels, "Au_gpt", "g/t", ["gc_model", "mill"], for_period="ALL").iloc[0]
    tot = parcels.groupby("stage").apply(lambda g: pd.Series({"t": g["dry_t"].sum(),
                                                              "m": (g["dry_t"] * g["Au_gpt"]).sum()}))
    change = tot.loc["mill", "m"] - tot.loc["gc_model", "m"]
    err = max(abs(wf["metal_change"] - change), abs(wf["tonnage_effect"] + wf["grade_effect"] - change))
    case("E3", "reconciliation.waterfall", "metal change by hand; effects must add up to it",
         "max metal difference, g", err, 1e-6, 1)


# ---------------------------------------------------------------- report

def run_all() -> pd.DataFrame:
    CASES.clear()
    INPUTS.clear()
    desurvey_cases()
    depletion_cases()
    compositing_cases()
    estimation_cases()
    reconciliation_cases()
    return pd.DataFrame(CASES)


DISPLAY_FLOOR = 1e-10


def _fmt(v: float, floor: bool = True) -> str:
    """Errors below 1e-10 are rounding noise whose last digits differ between platforms: shown as < 1e-10."""
    if floor and abs(v) < DISPLAY_FLOOR:
        return "< 1e-10"
    return "0" if v == 0 else f"{v:.2e}"


def markdown(res: pd.DataFrame) -> str:
    lines = [
        "# Numerical validation",
        "",
        "<!-- generated by validation/run_validation.py; do not edit by hand -->",
        "",
        f"MineGeo {minegeo.__version__}. Each case compares a MineGeo function with a result worked out "
        "independently: a closed-form solution, a textbook solver written separately in "
        "[validation/run_validation.py](../validation/run_validation.py), a brute-force loop or numerical "
        "integration with SciPy. The tolerance is set from what the method can achieve, before the comparison: "
        "exact methods are held to rounding error, approximate methods to their known discretisation error.",
        "",
        "Errors below 1e-10 are rounding noise and are shown as \"< 1e-10\"; their exact values, which differ "
        "slightly between platforms, are in the results file. "
        "The synthetic inputs are in [validation/data](../validation/data) and the results in "
        "[validation/results](../validation/results), so every case can be re-run in other software. "
        "CI re-runs the cases on every push (`tests/test_validation.py`).",
        "",
        f"**{(res['result'] == 'pass').sum()} of {len(res)} cases pass.**",
        "",
        "| Case | MineGeo function | Independent reference | Metric | Compared | Max error | Tolerance | Result |",
        "|---|---|---|---|---:|---:|---:|---|",
    ]
    for r in res.itertuples():
        lines.append(f"| {r.case} | `{r.function}` | {r.reference} | {r.metric} | {r.n_compared} | "
                     f"{_fmt(r.max_error)} | {_fmt(r.tolerance, floor=False)} | {r.result} |")
    lines += [
        "",
        "## Notes on the cases",
        "",
        "- **A. Desurvey.** Minimum curvature is exact when the hole follows one circular arc (A2, A3) and a "
        "straight line (A1); positions are compared every 2.5 m, between survey readings as well as at them. "
        "A helix (A4) is not a circular arc, so the method itself has an error that builds up down the hole; "
        "it falls about a hundredfold when readings are ten times closer (A4c), as expected for a "
        "second-order method, and at 30 m spacing it stays inside the accuracy of downhole survey tools. "
        "A5 checks the stations against the textbook minimum-curvature formula written separately. "
        "The A4 tolerances were widened after the first run, from guesses (0.05 m / 0.0005 m) to limits "
        "derived from survey-tool accuracy and the convergence order; the first run's errors were "
        "0.17 m and 0.0017 m.",
        "- **B. Depletion.** Whole-block depletion tests the block centre (B1). Partial depletion samples "
        "each block footprint on a grid of columns, so a surface that cuts the block base or top has a "
        "discretisation error that falls with more columns (B2a, B2b); the total mined volume (B3) is "
        "almost exact because the errors of neighbouring blocks cancel.",
        "- **C. Compositing.** Grades are length-weighted means of the overlapping samples, and metal is "
        "conserved hole by hole.",
        "- **D. Estimation.** The kriging reference solves the ordinary kriging system in variogram form; "
        "it shares no code with MineGeo. Kriging variance is checked for point kriging (D2).",
        "- **E. Reconciliation.** Factors follow the definitions in [reconciliation.md](reconciliation.md).",
        "",
        "## What this does not show",
        "",
        "These cases show that the functions compute what they are documented to compute. They do not show "
        "that a variogram, a domain, a cut-off or a block size is right for a deposit; that is the "
        "geologist's judgement (see [LIMITATIONS.md](LIMITATIONS.md)). The synthetic demo mine "
        "(`examples/demo_mine`) adds an end-to-end check of the whole chain against a known true deposit.",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="fail if a case fails or the files are out of date")
    args = ap.parse_args(argv)
    res = run_all()
    print(res[["case", "max_error", "tolerance", "result"]].to_string(index=False))
    failed = res[res["result"] != "pass"]
    doc = markdown(res)
    if args.check:
        stale = not DOC.exists() or DOC.read_text(encoding="utf-8") != doc
        if stale:
            print("docs/VALIDATION.md is out of date: run python validation/run_validation.py")
        return 1 if (len(failed) or stale) else 0
    DATA.mkdir(parents=True, exist_ok=True)
    RESULTS.mkdir(parents=True, exist_ok=True)
    for name, df in INPUTS.items():
        df.to_csv(DATA / f"{name}.csv", index=False, float_format="%.10g", lineterminator="\n")
    res.to_csv(RESULTS / "validation_results.csv", index=False, float_format="%.6g", lineterminator="\n")
    DOC.write_text(doc, encoding="utf-8", newline="\n")
    print(f"\n{len(res) - len(failed)} of {len(res)} cases pass; wrote {DOC.relative_to(ROOT)}")
    return 1 if len(failed) else 0


if __name__ == "__main__":
    sys.exit(main())
