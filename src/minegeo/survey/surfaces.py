"""Read survey surfaces into the regular ``x, y, z`` grid the depletion functions use.

Supported files:

- ``.csv`` / ``.txt`` / ``.xyz``: points with ``x, y, z`` columns (any case), or the first three numeric columns.
- ``.asc``: ESRI ASCII grid (``ncols, nrows, xllcorner|xllcenter, yllcorner|yllcenter, cellsize, NODATA_value``).
- ``.dxf``: ASCII DXF with ``3DFACE``, ``POINT``, ``VERTEX`` or ``LWPOLYLINE`` (elevation) entities - the usual
  export of a surveyed pickup or a triangulated surface.
- ``.tif`` / ``.tiff``: GeoTIFF, only when the optional ``rasterio`` package is installed.

Scattered points (DXF, irregular XYZ) are gridded by linear interpolation inside their outline (NaN outside), at
the given cell size or, by default, about the median point spacing.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
from scipy.interpolate import griddata
from scipy.spatial import cKDTree


def is_regular(df: pd.DataFrame) -> bool:
    """True when the points form a complete regular grid (one z per x, y node)."""
    xs, ys = df["x"].unique(), df["y"].unique()
    return len(xs) * len(ys) == len(df) and not df.duplicated(["x", "y"]).any()


def to_grid(points: pd.DataFrame, cell: float | None = None) -> pd.DataFrame:
    """Grid scattered ``x, y, z`` points onto a regular grid (linear interpolation, NaN outside the points).

    Raises:
        ValueError: fewer than three points.
    """
    p = points.dropna(subset=["x", "y", "z"]).drop_duplicates(["x", "y"])
    if len(p) < 3:
        raise ValueError("a surface needs at least three points")
    xy = p[["x", "y"]].to_numpy(float)
    if cell is None:
        d, _ = cKDTree(xy).query(xy, k=2)
        cell = float(np.median(d[:, 1])) or 1.0
    xs = np.arange(xy[:, 0].min(), xy[:, 0].max() + cell / 2, cell)
    ys = np.arange(xy[:, 1].min(), xy[:, 1].max() + cell / 2, cell)
    gx, gy = np.meshgrid(xs, ys, indexing="ij")
    gz = griddata(xy, p["z"].to_numpy(float), (gx, gy), method="linear")
    return pd.DataFrame({"x": gx.ravel(), "y": gy.ravel(), "z": gz.ravel()})


def _read_points(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path, sep=None, engine="python")
    low = {c.lower().strip(): c for c in df.columns}
    if {"x", "y", "z"} <= set(low):
        return pd.DataFrame({k: pd.to_numeric(df[low[k]], errors="coerce") for k in ("x", "y", "z")})
    num = df.apply(pd.to_numeric, errors="coerce").dropna(axis=1, how="all")
    if num.shape[1] < 3:
        raise ValueError(f"{path.name}: no x, y, z columns found")
    return pd.DataFrame({"x": num.iloc[:, 0], "y": num.iloc[:, 1], "z": num.iloc[:, 2]})


def read_esri_ascii(path: str | Path) -> pd.DataFrame:
    """ESRI ASCII grid as ``x, y, z`` points at the cell centres (NODATA -> NaN)."""
    head, rows = {}, []
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            parts = line.split()
            if not parts:
                continue
            if parts[0].replace("_", "").isalpha() and len(parts) == 2:
                head[parts[0].lower()] = float(parts[1])
            else:
                rows.append([float(v) for v in parts])
    name = Path(path).name
    need = [k for k in ("ncols", "nrows", "cellsize") if k not in head]
    if need or not ({"xllcenter", "xllcorner"} & set(head)) or not ({"yllcenter", "yllcorner"} & set(head)):
        raise ValueError(f"{name}: not an ESRI ASCII grid (header needs ncols, nrows, xll/yll corner or centre "
                         "and cellsize)")
    nc, nr, cs = int(head["ncols"]), int(head["nrows"]), head["cellsize"]
    x0 = head["xllcenter"] if "xllcenter" in head else head["xllcorner"] + cs / 2
    y0 = head["yllcenter"] if "yllcenter" in head else head["yllcorner"] + cs / 2
    values = np.array([v for r in rows for v in r], float)
    if values.size < nc * nr:
        raise ValueError(f"{name}: the header says {nr} x {nc} = {nr * nc} cells but the file has {values.size} "
                         "values (file cut short?)")
    z = values[: nc * nr].reshape(nr, nc)
    if "nodata_value" in head:
        z[z == head["nodata_value"]] = np.nan
    gx, gy = np.meshgrid(x0 + np.arange(nc) * cs, y0 + (nr - 1 - np.arange(nr)) * cs)
    return pd.DataFrame({"x": gx.ravel(), "y": gy.ravel(), "z": z.ravel()})


def read_dxf_points(path: str | Path) -> pd.DataFrame:
    """Vertices of 3DFACE, POINT, VERTEX and LWPOLYLINE entities of an ASCII DXF file.

    Raises:
        ValueError: no usable entity was found (e.g. a binary DXF).
    """
    with open(path, encoding="utf-8", errors="replace") as fh:
        lines = [ln.strip() for ln in fh]
    pairs = list(zip(lines[0::2], lines[1::2]))
    pts: list[tuple[float, float, float]] = []
    ent: str | None = None
    cur: dict[str, float] = {}
    elev = 0.0

    def flush():
        if ent == "3DFACE":
            for k in range(4):                                # corners: codes 10/20/30 ... 13/23/33
                if all(f"{a}{k}" in cur for a in (1, 2, 3)):
                    pts.append((cur[f"1{k}"], cur[f"2{k}"], cur[f"3{k}"]))
        elif ent in ("POINT", "VERTEX") and all(f"{a}0" in cur for a in (1, 2, 3)):
            pts.append((cur["10"], cur["20"], cur["30"]))

    xs: list[float] = []
    for code, val in pairs:
        if code == "0":
            flush()
            ent, cur, xs = val.upper(), {}, []
            continue
        if ent is None:
            continue
        if ent == "LWPOLYLINE":
            if code == "38":
                elev = float(val)
            elif code == "10":
                xs.append(float(val))
            elif code == "20" and xs:
                pts.append((xs[-1], float(val), elev))
            continue
        if code in ("10", "20", "30", "11", "21", "31", "12", "22", "32", "13", "23", "33"):
            cur[code] = float(val)
    flush()
    if not pts:
        raise ValueError("no 3DFACE, POINT, VERTEX or LWPOLYLINE found - export the surface as an ASCII DXF")
    return pd.DataFrame(pts, columns=["x", "y", "z"]).drop_duplicates()


def read_surface(path: str | Path, cell: float | None = None) -> pd.DataFrame:
    """A survey surface as a regular ``x, y, z`` grid, whatever the file format (see module notes).

    Raises:
        ValueError: unsupported format, or a GeoTIFF without the rasterio package.
    """
    path = Path(path)
    ext = path.suffix.lower()
    if ext in (".csv", ".txt", ".xyz"):
        pts = _read_points(path)
    elif ext == ".asc":
        pts = read_esri_ascii(path)
    elif ext == ".dxf":
        pts = read_dxf_points(path)
    elif ext in (".tif", ".tiff"):
        try:
            import rasterio
        except ImportError as exc:
            raise ValueError("reading GeoTIFF needs the rasterio package; or export the surface as an ESRI ASCII "
                             "grid (.asc) or XYZ") from exc
        with rasterio.open(path) as src:
            z = src.read(1).astype(float)
            if src.nodata is not None:
                z[z == src.nodata] = np.nan
            rows, cols = np.mgrid[0:src.height, 0:src.width]
            x, y = rasterio.transform.xy(src.transform, rows.ravel(), cols.ravel())
        pts = pd.DataFrame({"x": np.asarray(x), "y": np.asarray(y), "z": z.ravel()})
    else:
        raise ValueError(f"unsupported surface file {path.name}; use CSV/XYZ, ESRI ASCII (.asc), DXF or GeoTIFF")
    pts = pts.dropna(subset=["x", "y"])
    return pts if (cell is None and is_regular(pts)) else to_grid(pts.dropna(subset=["z"]), cell)
