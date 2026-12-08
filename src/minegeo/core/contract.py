"""The MineGeo data contract: column names, types and units of the tables every module reads and writes.

One contract is shared by every MineGeo module (and by import/export profiles), so a file prepared for one step
works in the next. Conventions:

- Lengths and coordinates in metres; the coordinate reference system is declared per collar (``crs``), never
  assumed.
- ``dip`` is negative downwards (-90 = vertical down); ``azimuth`` is degrees clockwise from grid north, 0-360.
- Grade columns are named ``<element>_<unit>`` (``Au_gpt``, ``Cu_pct``, ``Ag_ppm``, ``Au_ppb``), so the unit travels
  with the column. A missing grade is never zero.
- Intervals are ``from_m`` < ``to_m`` along the hole, measured from the collar.

:func:`validate` checks a table against the contract and returns one issue per problem with a level: ``error`` (the
row cannot be used), ``warning`` (usable, but look at it) or ``info``.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

import numpy as np
import pandas as pd

GRADE_RE = re.compile(r"^([A-Z][a-z]?)_(gpt|ppm|ppb|pct)$")
SUFFIX_UNIT = {"gpt": "g/t", "ppm": "ppm", "ppb": "ppb", "pct": "%"}


@dataclass(frozen=True)
class Field:
    """One column of a contract table."""

    name: str
    dtype: str                 # text, float, int, date
    required: bool = False
    unit: str = ""
    minimum: float | None = None
    maximum: float | None = None
    description: str = ""


CONTRACT: dict[str, tuple[Field, ...]] = {
    "collar": (
        Field("hole_id", "text", True, description="Hole name, unique"),
        Field("x", "float", True, "m", description="Easting"),
        Field("y", "float", True, "m", description="Northing"),
        Field("z", "float", True, "m", description="Collar elevation"),
        Field("depth", "float", True, "m", 0, description="End-of-hole depth"),
        Field("crs", "text", True, description="Coordinate reference system, e.g. EPSG:32633"),
        Field("azimuth", "float", False, "deg", 0, 360, "Collar azimuth, used when the hole has no survey"),
        Field("dip", "float", False, "deg", -90, 90, "Collar dip (negative down), used when the hole has no survey"),
        Field("hole_type", "text", description="RC, DD, GC ..."),
        Field("dataset", "text", description="Project or dataset"),
    ),
    "survey": (
        Field("hole_id", "text", True, description="Hole name, must be in the collar table"),
        Field("depth", "float", True, "m", 0, description="Depth of the reading"),
        Field("azimuth", "float", True, "deg", 0, 360, "Azimuth, degrees from grid north"),
        Field("dip", "float", True, "deg", -90, 90, "Dip, negative down"),
    ),
    "interval": (
        Field("hole_id", "text", True, description="Hole name, must be in the collar table"),
        Field("from_m", "float", True, "m", 0, description="Interval start"),
        Field("to_m", "float", True, "m", 0, description="Interval end"),
        Field("sample_id", "text", description="Sample number"),
        Field("domain", "text", description="Domain or lithology code; composites break where it changes"),
    ),
    "block": (
        Field("x", "float", True, "m", description="Block centre easting"),
        Field("y", "float", True, "m", description="Block centre northing"),
        Field("z", "float", True, "m", description="Block centre elevation"),
        Field("dx", "float", True, "m", 0, description="Block size east"),
        Field("dy", "float", True, "m", 0, description="Block size north"),
        Field("dz", "float", True, "m", 0, description="Block size vertical"),
        Field("density", "float", False, "t/m3", 0.5, 8, "Dry bulk density"),
        Field("domain", "text", description="Domain code"),
        Field("class", "text", description="Resource class or ore class"),
    ),
    "polygon": (
        Field("polygon_id", "text", True, description="Polygon name, e.g. ORE-01"),
        Field("bench", "text", description="Bench or level"),
        Field("material_class", "text", description="Ore class or waste"),
        Field("wkt", "text", True, description="Polygon outline as WKT, in the declared CRS"),
        Field("crs", "text", True, description="Coordinate reference system"),
        Field("status", "text", description="draft or approved"),
        Field("approved_by", "text", description="Who approved the polygon"),
    ),
}

GRADE_TABLES = {"interval", "block"}


def grade_columns(columns: Iterable[str]) -> dict[str, str]:
    """Grade columns among ``columns`` and their units, e.g. ``{"Au_gpt": "g/t"}``."""
    out = {}
    for c in columns:
        m = GRADE_RE.match(str(c))
        if m:
            out[str(c)] = SUFFIX_UNIT[m.group(2)]
    return out


def fields(table: str) -> tuple[Field, ...]:
    """Fields of a contract table.

    Raises:
        KeyError: unknown table.
    """
    if table not in CONTRACT:
        raise KeyError(f"unknown contract table {table!r}; use one of {sorted(CONTRACT)}")
    return CONTRACT[table]


def _issue(level, check, message, row=None, column=None, value=None):
    return {"row": row, "column": column, "value": value, "level": level, "check": check, "message": message}


def validate(df: pd.DataFrame, table: str, collar: pd.DataFrame | None = None) -> pd.DataFrame:
    """Check a table against the contract.

    Args:
        df: the table, columns named as in the contract.
        table: ``collar``, ``survey``, ``interval``, ``block`` or ``polygon``.
        collar: the collar table, to check that survey and interval holes exist and lie within the hole depth.

    Returns:
        Issues with ``row`` (0-based index position), ``column``, ``value``, ``level``, ``check``, ``message``.
    """
    spec = fields(table)
    out: list[dict] = []
    for f in spec:
        if f.required and f.name not in df.columns:
            out.append(_issue("error", "missing_column", f"required column {f.name!r} is missing", column=f.name))
    if any(i["check"] == "missing_column" for i in out):
        return pd.DataFrame(out, columns=["row", "column", "value", "level", "check", "message"])

    for f in spec:
        if f.name not in df.columns:
            continue
        s = df[f.name]
        if f.required:
            for r in np.flatnonzero(s.isna().to_numpy() | (s.astype(str).str.strip() == "").to_numpy()):
                out.append(_issue("error", "missing_value", f"{f.name} is empty", int(r), f.name))
        if f.dtype in ("float", "int"):
            num = pd.to_numeric(s, errors="coerce")
            for r in np.flatnonzero((num.isna() & s.notna()).to_numpy()):
                out.append(_issue("error", "not_number", f"{f.name} {s.iloc[r]!r} is not a number", int(r), f.name,
                                  s.iloc[r]))
            bad = ((num < f.minimum) if f.minimum is not None else False) | \
                  ((num > f.maximum) if f.maximum is not None else False)
            for r in np.flatnonzero(np.asarray(bad, dtype=bool)):
                lim = (f"{f.minimum:g}..{f.maximum:g}" if f.minimum is not None and f.maximum is not None
                       else f">= {f.minimum:g}" if f.minimum is not None else f"<= {f.maximum:g}")
                out.append(_issue("error", "out_of_range", f"{f.name} {num.iloc[r]:g} is outside "
                                  f"{lim} {f.unit}".rstrip(), int(r), f.name, s.iloc[r]))
    if table in GRADE_TABLES:
        for g, unit in grade_columns(df.columns).items():
            v = pd.to_numeric(df[g], errors="coerce")
            for r in np.flatnonzero(((v < 0) | ((v > 100) & (unit == "%"))).to_numpy()):
                out.append(_issue("error", "out_of_range", f"{g} {v.iloc[r]:g} {unit} is not a possible grade",
                                  int(r), g, df[g].iloc[r]))

    if table == "collar":
        for r in np.flatnonzero(df["hole_id"].duplicated(keep=False).to_numpy()):
            out.append(_issue("error", "duplicate_hole", f"hole {df['hole_id'].iloc[r]!r} appears more than once",
                              int(r), "hole_id"))
        crs = df["crs"].dropna().astype(str).str.strip().str.upper()
        crs = crs[crs != ""]
        if crs.nunique() > 1:
            main_crs = crs.mode().iloc[0]
            for r in np.flatnonzero((df["crs"].astype(str).str.strip().str.upper() != main_crs).to_numpy()
                                    & crs.reindex(df.index).notna().to_numpy()):
                out.append(_issue("error", "mixed_crs", f"crs {df['crs'].iloc[r]!r} differs from the rest of the "
                                  f"table ({main_crs}); reproject before combining holes", int(r), "crs",
                                  df["crs"].iloc[r]))
    if table in ("survey", "interval") and collar is not None and not {"hole_id", "depth"} <= set(collar.columns):
        missing = sorted({"hole_id", "depth"} - set(collar.columns))
        out.append(_issue("error", "collar_unusable", f"the collar table has no {' or '.join(missing)} column; "
                          "holes and depths were not checked against it", column=missing[0]))
    elif table in ("survey", "interval") and collar is not None:
        depth = dict(zip(collar["hole_id"], pd.to_numeric(collar["depth"], errors="coerce")))
        end = df["depth"] if table == "survey" else df["to_m"]
        for r, (h, d) in enumerate(zip(df["hole_id"], pd.to_numeric(end, errors="coerce"))):
            if h not in depth:
                out.append(_issue("error", "unknown_hole", f"hole {h!r} is not in the collar table", r, "hole_id"))
            elif pd.notna(d) and pd.notna(depth[h]) and d > depth[h] + 0.01:
                out.append(_issue("warning", "beyond_end_of_hole",
                                  f"{d:g} m is beyond the end of hole {h} ({depth[h]:g} m)", r))
    if table == "survey":
        for r in np.flatnonzero(df.duplicated(["hole_id", "depth"], keep=False).to_numpy()):
            out.append(_issue("error", "duplicate_survey", "two readings at the same depth", int(r), "depth"))
    if table == "interval":
        f_, t_ = pd.to_numeric(df["from_m"], errors="coerce"), pd.to_numeric(df["to_m"], errors="coerce")
        for r in np.flatnonzero((t_ <= f_).to_numpy()):
            out.append(_issue("error", "from_not_below_to", f"to_m {t_.iloc[r]:g} is not after from_m {f_.iloc[r]:g}",
                              int(r), "to_m"))
        order = pd.DataFrame({"h": df["hole_id"], "f": f_, "t": t_, "r": range(len(df))}).sort_values(["h", "f"])
        prev_t = order.groupby("h")["t"].shift()
        for r, pt, f0 in zip(order["r"], prev_t, order["f"]):
            if pd.notna(pt) and f0 < pt - 1e-6:
                out.append(_issue("error", "overlap", f"interval starting at {f0:g} m overlaps the previous one "
                                  f"(ends {pt:g} m)", int(r), "from_m"))
            elif pd.notna(pt) and f0 > pt + 1e-6:
                out.append(_issue("info", "gap", f"gap from {pt:g} to {f0:g} m", int(r), "from_m"))
    return pd.DataFrame(out, columns=["row", "column", "value", "level", "check", "message"])


def contract_markdown() -> str:
    """The contract as a Markdown document (written to ``docs/data_contract.md``)."""
    lines = ["# MineGeo data contract", "", (__doc__ or "").split("\n\n", 1)[1].split(":func:")[0].strip(), ""]
    for table, spec in CONTRACT.items():
        lines += [f"## {table}", "", "| Column | Type | Required | Unit | Range | Description |",
                  "|---|---|---|---|---|---|"]
        for f in spec:
            rng = "" if f.minimum is None and f.maximum is None else \
                f"{'' if f.minimum is None else f'{f.minimum:g}'}..{'' if f.maximum is None else f'{f.maximum:g}'}"
            lines.append(f"| `{f.name}` | {f.dtype} | {'yes' if f.required else 'no'} | {f.unit} | {rng} | "
                         f"{f.description} |")
        if table in GRADE_TABLES:
            lines.append("| `<El>_<unit>` | float | no | g/t, ppm, ppb, % | >= 0 "
                         "| Grade columns, e.g. `Au_gpt`, `Cu_pct` |")
        lines.append("")
    return "\n".join(lines)
