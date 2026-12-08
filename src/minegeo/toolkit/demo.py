"""Synthetic demo deposit: a small open-pit gold vein drilled on a grid, for trying MineGeo without real data.

The vein strikes north-south and dips 60 degrees east; holes are drilled west-dipping across it. Gold is low in the
host rock and high inside the vein, with lognormal scatter; silver follows gold. Every number is made up (fixed
random seed), so the files can be shared and the results repeated.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

CRS = "LOCAL:MINE_GRID"     # a local mine grid: the demo is not anywhere real
ORIGIN = (10000.0, 50000.0, 1000.0)


def demo_deposit(n_lines: int = 6, holes_per_line: int = 5, spacing: float = 25.0, seed: int = 7) -> dict:
    """Collar, survey and assay tables of the demo deposit (MineGeo data contract columns).

    Returns:
        ``{"collar": DataFrame, "survey": DataFrame, "assay": DataFrame}``.
    """
    rng = np.random.default_rng(seed)
    x0, y0, z0 = ORIGIN
    collars, surveys, assays = [], [], []
    vein_normal = np.array([np.sin(np.radians(60)), 0.0, np.cos(np.radians(60))])   # dips 60 E, strikes N
    vein_point = np.array([x0 + 60.0, y0, z0])
    for i in range(n_lines):
        for j in range(holes_per_line):
            hole = f"DH{i + 1:02d}{j + 1:02d}"
            cx, cy = x0 + 40 + j * spacing, y0 + i * spacing
            cz = z0 + rng.normal(0, 1.5)
            depth = float(rng.choice([90, 100, 110, 120]))
            az0, dip0 = 270.0 + rng.normal(0, 2), -60.0 + rng.normal(0, 1.5)
            collars.append({"hole_id": hole, "x": round(cx, 2), "y": round(cy, 2), "z": round(cz, 2),
                            "depth": depth, "crs": CRS, "azimuth": round(az0, 1), "dip": round(dip0, 1),
                            "hole_type": "RC", "dataset": "DEMO"})
            for d in np.arange(0, depth + 0.1, 30.0):
                surveys.append({"hole_id": hole, "depth": float(d), "azimuth": round(az0 + d * 0.02, 2),
                                "dip": round(dip0 + d * 0.03, 2)})
            # approximate sample positions along a straight trace for the synthetic grades
            v = np.array([np.cos(np.radians(dip0)) * np.sin(np.radians(az0)),
                          np.cos(np.radians(dip0)) * np.cos(np.radians(az0)), np.sin(np.radians(dip0))])
            for f in np.arange(0, depth, 1.0):
                p = np.array([cx, cy, cz]) + v * (f + 0.5)
                dist = abs(np.dot(p - vein_point, vein_normal))
                in_vein = dist < 2.5
                mean = 2.8 if in_vein else (0.6 if dist < 8 else 0.05)
                au = float(np.round(rng.lognormal(np.log(mean), 0.7), 3))
                ag = float(np.round(au * rng.uniform(4, 9), 2))
                if rng.random() < 0.02:
                    au, ag = np.nan, np.nan                     # a few unsampled intervals
                assays.append({"hole_id": hole, "from_m": float(f), "to_m": float(f + 1.0),
                               "sample_id": f"S{len(assays) + 100001}", "domain": "VEIN" if in_vein else "HOST",
                               "Au_gpt": au, "Ag_gpt": ag})
    return {"collar": pd.DataFrame(collars), "survey": pd.DataFrame(surveys), "assay": pd.DataFrame(assays)}


CRM_CERTIFICATES = pd.DataFrame([
    {"standard_id": "STD-A", "grade": "Au_gpt", "certified": 1.52, "sd": 0.06},
    {"standard_id": "STD-A", "grade": "Ag_gpt", "certified": 9.8, "sd": 0.5},
    {"standard_id": "STD-B", "grade": "Au_gpt", "certified": 5.10, "sd": 0.18},
    {"standard_id": "STD-B", "grade": "Ag_gpt", "certified": 31.0, "sd": 1.4},
])


def demo_qaqc(n_batches: int = 3, samples_per_batch: int = 40, seed: int = 11) -> dict:
    """Synthetic assay batches with CRMs, blanks and field duplicates (one CRM failure, one dirty blank).

    Returns:
        ``{"assays": DataFrame, "certificates": DataFrame}``.
    """
    rng = np.random.default_rng(seed)
    rows = []
    n = 0
    for b in range(1, n_batches + 1):
        batch = f"WO-{b:03d}"
        originals = []
        for _ in range(samples_per_batch):
            n += 1
            au = float(np.round(rng.lognormal(np.log(0.8), 1.0), 3))
            rows.append({"sample_id": f"S{n:05d}", "batch": batch, "sample_type": "RC", "standard_id": "",
                         "parent_id": "", "Au_gpt": au, "Ag_gpt": round(au * rng.uniform(4, 9), 2)})
            originals.append(rows[-1])
        for sid, cert in (("STD-A", (1.52, 0.06, 9.8, 0.5)), ("STD-B", (5.10, 0.18, 31.0, 1.4))):
            n += 1
            au = cert[0] + rng.normal(0, cert[1] * 0.8)
            if b == 2 and sid == "STD-B":
                au = cert[0] + 3.5 * cert[1]                    # a failed CRM
            rows.append({"sample_id": f"S{n:05d}", "batch": batch, "sample_type": "CRM", "standard_id": sid,
                         "parent_id": "", "Au_gpt": round(au, 3),
                         "Ag_gpt": round(cert[2] + rng.normal(0, cert[3] * 0.8), 2)})
        for k in range(2):
            n += 1
            au = 0.12 if (b == 3 and k == 0) else round(abs(rng.normal(0.004, 0.003)), 3)   # one dirty blank
            rows.append({"sample_id": f"S{n:05d}", "batch": batch, "sample_type": "BLK", "standard_id": "",
                         "parent_id": "", "Au_gpt": au, "Ag_gpt": round(abs(rng.normal(0.1, 0.05)), 2)})
        for o in rng.choice(len(originals), 3, replace=False):
            n += 1
            src = originals[o]
            rows.append({"sample_id": f"S{n:05d}", "batch": batch, "sample_type": "FDUP", "standard_id": "",
                         "parent_id": src["sample_id"],
                         "Au_gpt": round(src["Au_gpt"] * rng.lognormal(0, 0.15), 3),
                         "Ag_gpt": round(src["Ag_gpt"] * rng.lognormal(0, 0.12), 2)})
    return {"assays": pd.DataFrame(rows), "certificates": CRM_CERTIFICATES.copy()}


def write_demo(folder: str | Path) -> dict[str, Path]:
    """Write the demo deposit (``demo_collar``, ``demo_survey``, ``demo_assay``) and the QA/QC demo
    (``demo_qaqc_assays``, ``demo_qaqc_certificates``) as CSV files."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    paths = {}
    tables = {**demo_deposit(), **{f"qaqc_{k}": v for k, v in demo_qaqc().items()}}
    for name, df in tables.items():
        p = folder / f"demo_{name}.csv"
        df.to_csv(p, index=False)
        paths[name] = p
    return paths
