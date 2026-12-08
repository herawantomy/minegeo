"""Digmap: ore polygons from grade-control blocks, polygon outlines as WKT, tonnes per polygon, and approval.

``propose_polygons`` takes the blocks marked as ore on each bench, removes parts narrower than the minimum mining
width (a morphological opening with a square of that width), joins touching blocks into polygons and draws each
outline along the block edges. Every proposal is ``draft`` until a person approves it (decision A3); the outline
can be edited in QGIS and read back. ``polygon_tonnes`` reports tonnes, grade and metal of the blocks whose
centres fall inside any polygon - ore polygons, blast outlines or dig blocks - split by block class when the
blocks have one (blast tonnes). Outlines use the CRS of the blocks, which the caller declares.
"""

from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict

import numpy as np
import pandas as pd
from scipy import ndimage

from minegeo.core.contract import grade_columns
from minegeo.core.units import contained_metal, grade_from_metal, metal_unit

DRAFT, APPROVED = "draft", "approved"


# --- outlines --------------------------------------------------------------------------------------------------

def _rings_from_cells(cells: set[tuple[int, int]]) -> list[list[tuple[int, int]]]:
    """Closed boundary rings (grid-corner coordinates) of a set of cells; interior on the left of each edge."""
    edges: dict[tuple[int, int], list[tuple[int, int]]] = defaultdict(list)
    for i, j in cells:
        if (i, j - 1) not in cells:
            edges[(i, j)].append((i + 1, j))
        if (i + 1, j) not in cells:
            edges[(i + 1, j)].append((i + 1, j + 1))
        if (i, j + 1) not in cells:
            edges[(i + 1, j + 1)].append((i, j + 1))
        if (i - 1, j) not in cells:
            edges[(i, j + 1)].append((i, j))
    rings = []
    while edges:
        start = next(iter(edges))
        ring, cur, prev_dir = [start], start, None
        while True:
            options = edges[cur]
            if len(options) == 1 or prev_dir is None:
                nxt = options[0]
            else:                                     # pinch point: turn left first, keeps rings apart
                def turn(o, d=prev_dir, c=cur):
                    v = (o[0] - c[0], o[1] - c[1])
                    return -(d[0] * v[1] - d[1] * v[0])
                nxt = min(options, key=turn)
            options.remove(nxt)
            if not options:
                del edges[cur]
            prev_dir = (nxt[0] - cur[0], nxt[1] - cur[1])
            cur = nxt
            if cur == start:
                break
            ring.append(cur)
        rings.append(_simplify(ring))
    return rings


def _simplify(ring: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Drop vertices in the middle of straight runs."""
    out = []
    n = len(ring)
    for k in range(n):
        a, b, c = ring[k - 1], ring[k], ring[(k + 1) % n]
        if (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0]) != 0:
            out.append(b)
    return out or ring


def _area(ring) -> float:
    x = np.array([p[0] for p in ring], float)
    y = np.array([p[1] for p in ring], float)
    return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(np.roll(x, -1), y))


def rings_to_wkt(rings: list[list[tuple[float, float]]]) -> str:
    """WKT POLYGON (one outer ring, holes after) or MULTIPOLYGON from rings; orientation decides outer vs hole."""
    outers = [r for r in rings if _area(r) > 0]
    holes = [r for r in rings if _area(r) <= 0]
    fmt = lambda r: "(" + ", ".join(f"{x:.3f} {y:.3f}" for x, y in list(r) + [r[0]]) + ")"   # noqa: E731
    if len(outers) == 1:
        return "POLYGON (" + ", ".join(fmt(r) for r in outers + holes) + ")"
    return "MULTIPOLYGON (" + ", ".join("(" + fmt(r) + ")" for r in outers) + ")"


def parse_wkt(wkt: str) -> list[np.ndarray]:
    """All rings of a WKT POLYGON or MULTIPOLYGON as arrays of (x, y); holes are handled by the even-odd rule.

    Raises:
        ValueError: not a polygon.
    """
    text = str(wkt).strip()
    if not re.match(r"^(MULTI)?POLYGON\s*(Z\s*)?\(", text, re.I):
        raise ValueError(f"not a WKT POLYGON / MULTIPOLYGON: {text[:40]!r}")
    rings = []
    for body in re.findall(r"\(([^()]+)\)", text):
        pts = [tuple(float(v) for v in p.split()[:2]) for p in body.split(",") if p.strip()]
        if len(pts) >= 3:
            rings.append(np.array(pts))
    if not rings:
        raise ValueError("the polygon has no ring")
    return rings


def inside(x, y, rings: list[np.ndarray]) -> np.ndarray:
    """Points inside the polygon (even-odd rule over all rings, so holes are excluded)."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    res = np.zeros(len(x), bool)
    for r in rings:
        x1, y1 = r[:, 0], r[:, 1]
        x2, y2 = np.roll(x1, -1), np.roll(y1, -1)
        for a, b, c, d in zip(x1, y1, x2, y2):
            if b == d:
                continue
            cross = ((b > y) != (d > y)) & (x < (c - a) * (y - b) / (d - b) + a)
            res ^= cross
    return res


# --- proposals ---------------------------------------------------------------------------------------------------

def propose_polygons(blocks: pd.DataFrame, ore: pd.Series | np.ndarray, *, min_width: float, crs: str,
                     prefix: str = "ORE", material_class: str = "Ore",
                     density: float | str = "density") -> tuple[pd.DataFrame, pd.Series]:
    """Ore polygons per bench from the ore blocks, honouring a minimum mining width.

    Args:
        blocks: regular blocks with ``x, y, z, dx, dy, dz`` and grade columns.
        ore: True for ore blocks.
        min_width: minimum mining width, m (rounded up to whole blocks).
        crs: CRS of the block coordinates, written on every polygon.
        prefix, material_class: polygon names (``ORE-995-01``) and class.
        density: column name or one value (t/m3).

    Returns:
        ``(polygons, polygon_of_block)``: contract ``polygon`` rows (``status`` draft) with ``bench, blocks,
        area_m2, tonnes`` and grades; and each block's polygon id ("" outside any polygon).
    """
    ore = np.asarray(ore, bool)
    dx, dy = float(blocks["dx"].iloc[0]), float(blocks["dy"].iloc[0])
    wx, wy = max(1, int(np.ceil(min_width / dx - 1e-9))), max(1, int(np.ceil(min_width / dy - 1e-9)))
    x0, y0 = blocks["x"].min() - dx / 2, blocks["y"].min() - dy / 2
    ii = np.rint((blocks["x"].to_numpy() - x0 - dx / 2) / dx).astype(int)
    jj = np.rint((blocks["y"].to_numpy() - y0 - dy / 2) / dy).astype(int)
    z = blocks["z"].round(3).to_numpy()
    ton = (blocks["dx"] * blocks["dy"] * blocks["dz"] *
           (blocks[density] if isinstance(density, str) and density in blocks else
            (density if not isinstance(density, str) else 2.7))).to_numpy(float)
    grades = grade_columns(blocks.columns)
    owner = np.full(len(blocks), "", dtype=object)
    rows = []
    for zz in sorted(np.unique(z), reverse=True):
        on = np.flatnonzero(z == zz)
        sel = on[ore[on]]
        if len(sel) == 0:
            continue
        grid = np.zeros((ii.max() + 1, jj.max() + 1), bool)
        grid[ii[sel], jj[sel]] = True
        opened = ndimage.binary_opening(grid, structure=np.ones((wx, wy), bool))
        lab, n = ndimage.label(opened)
        bench = f"{zz:g}"
        for k in range(1, n + 1):
            ci, cj = np.nonzero(lab == k)
            cells = set(zip(ci.tolist(), cj.tolist()))
            members = on[np.isin(ii[on] * 100000 + jj[on], ci * 100000 + cj)]
            pid = f"{prefix}-{bench}-{k:02d}"
            owner[members] = pid
            rings = [[(x0 + a * dx, y0 + b * dy) for a, b in r] for r in _rings_from_cells(cells)]
            rec = {"polygon_id": pid, "bench": bench, "material_class": material_class, "wkt": rings_to_wkt(rings),
                   "crs": crs, "status": DRAFT, "approved_by": "", "blocks": len(members),
                   "area_m2": len(cells) * dx * dy, "tonnes": float(ton[members].sum())}
            for col, unit in grades.items():
                v = blocks[col].to_numpy(float)[members]
                ok = ~np.isnan(v)
                m = float(contained_metal(ton[members][ok], v[ok], unit).sum())
                rec[col] = float(grade_from_metal(m, ton[members][ok].sum(), unit)) if ok.any() else np.nan
            rows.append(rec)
    return pd.DataFrame(rows), pd.Series(owner, index=blocks.index, name="polygon_id")


def _bench_rl(value) -> float:
    """Elevation in a bench label: 995, "995", "RL995", "995.0 m" -> 995.0; NaN when there is none."""
    m = re.search(r"-?\d+(?:\.\d+)?", str(value)) if value is not None and not (
        isinstance(value, float) and np.isnan(value)) else None
    return float(m.group()) if m else np.nan


def polygon_tonnes(polygons: pd.DataFrame, blocks: pd.DataFrame, *, density: float | str = "density",
                   class_col: str | None = "class", bench_rl: str = "centre") -> pd.DataFrame:
    """Tonnes, grade and metal of the blocks inside each polygon (block-centre test), split by block class.

    A polygon whose ``bench`` holds an elevation (``995`` or ``RL995``) only takes blocks of that bench;
    ``bench_rl`` says whether that elevation is the block ``centre``, the bench ``floor`` or its ``top``. Without
    a bench every bench is used. Rows: one per polygon and class (``class`` = "All" when the blocks have none).

    Raises:
        ValueError: unknown ``bench_rl``.
    """
    if bench_rl not in ("centre", "floor", "top"):
        raise ValueError("bench_rl must be 'centre', 'floor' or 'top'")
    ton = (blocks["dx"] * blocks["dy"] * blocks["dz"] *
           (blocks[density] if isinstance(density, str) and density in blocks else
            (density if not isinstance(density, str) else 2.7))).to_numpy(float)
    grades = grade_columns(blocks.columns)
    has_cls = class_col is not None and class_col in blocks.columns
    rows = []
    for _, p in polygons.iterrows():
        rings = parse_wkt(p["wkt"])
        m = inside(blocks["x"], blocks["y"], rings)
        bench = _bench_rl(p.get("bench"))
        if pd.notna(bench):
            half = blocks["dz"].to_numpy(float) / 2
            centre = bench + {"centre": 0.0, "floor": 1.0, "top": -1.0}[bench_rl] * half   # centre of that bench
            m &= np.abs(blocks["z"].to_numpy(float) - centre) < half - 1e-6
        idx = np.flatnonzero(m)
        groups = blocks.iloc[idx].groupby(class_col).indices if has_cls else {"All": np.arange(len(idx))}
        for cls, local in groups.items():
            sel = idx[local]
            rec = {"polygon_id": p["polygon_id"], "class": cls, "blocks": len(sel), "tonnes": float(ton[sel].sum())}
            for col, unit in grades.items():
                v = blocks[col].to_numpy(float)[sel]
                ok = ~np.isnan(v)
                metal = float(contained_metal(ton[sel][ok], v[ok], unit).sum())
                rec[col] = float(grade_from_metal(metal, ton[sel][ok].sum(), unit)) if ok.any() else np.nan
                rec[f"{col.split('_')[0]}_metal_{metal_unit(unit)}"] = metal
            rows.append(rec)
        if not len(idx):
            rows.append({"polygon_id": p["polygon_id"], "class": "none", "blocks": 0, "tonnes": 0.0})
    return pd.DataFrame(rows)


def approve(polygons: pd.DataFrame, ids, by: str, comment: str = "", date: str | None = None) -> pd.DataFrame:
    """Mark polygons approved (decision A5: name, date, comment). ``ids`` = list of polygon ids or "all".

    Raises:
        ValueError: no name given, or an id that is not in the table.
    """
    if not str(by).strip():
        raise ValueError("give the name of the person approving")
    out = polygons.copy()
    if ids == "all":
        sel = pd.Series(True, index=out.index)
    else:
        ids = [str(i).strip() for i in ids if str(i).strip()]
        unknown = sorted(set(ids) - set(out["polygon_id"]))
        if unknown:
            raise ValueError(f"not in the polygon table: {', '.join(unknown)}")
        sel = out["polygon_id"].isin(ids)
    for col in ("approved_date", "approval_comment"):
        if col not in out.columns:
            out[col] = ""
    out["approved_by"] = out["approved_by"].astype(object) if "approved_by" in out else ""
    out.loc[sel, "status"] = APPROVED
    out.loc[sel, "approved_by"] = by
    out.loc[sel, "approved_date"] = date or dt.date.today().isoformat()
    out.loc[sel, "approval_comment"] = comment
    return out
