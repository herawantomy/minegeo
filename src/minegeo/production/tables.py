"""Production data contract: the four tables a mine sends to MineGeo for production, stockpile and plant work.

Tables (one Excel template each, see :mod:`minegeo.production.template`):

- ``movements``: truck movements (loads or tonnes) from a source to a destination per shift.
- ``stockpile``: stockpile additions, reclaims, adjustments and survey counts.
- ``mill_feed``: tonnes fed to the plant and the assayed head grade per shift or day.
- ``met_balance``: plant metallurgical balance per period (feed, concentrates or bullion, tailings).

Grade columns are named ``<element>_<unit>`` (``Au_gpt``, ``Cu_pct``, ``Ag_ppm``) so the unit travels with the
column. Dry tonnes may be given directly or as wet tonnes and moisture; MineGeo fills the dry tonnes and says so.
Codes (shift, material class ...) come from the template's ``Lists`` sheet, which a site may extend.

Every problem is one issue row with a level: ``error`` holds the row back, ``warning`` keeps it but asks for a
look, ``info`` records a value MineGeo filled in. A missing value is never treated as zero.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

GRADE_RE = re.compile(r"^([A-Z][a-z]?)_(gpt|ppm|ppb|pct)$")
SUFFIX_UNIT = {"gpt": "g/t", "ppm": "ppm", "ppb": "ppb", "pct": "%"}
UNIT_SUFFIX = {"g/t": "gpt", "ppm": "ppm", "ppb": "ppb", "%": "pct", "pct": "pct"}
DEFAULT_ELEMENTS = (("Au", "g/t"), ("Ag", "g/t"), ("Cu", "%"), ("Zn", "%"), ("Pb", "%"))
DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d %H:%M:%S", "%d/%m/%Y %H:%M")

DEFAULT_CODES: dict[str, list[str]] = {
    "shift": ["Day", "Night"],
    "source_type": ["Bench", "Stope", "Stockpile", "Development", "Other"],
    "destination_type": ["Crusher", "ROM pad", "Stockpile", "Waste dump", "Other"],
    "material_class": ["SHG", "HG", "MG", "LG", "Mineralised waste", "Waste"],
    "tonnes_basis": ["Truck factor", "Weighbridge", "Belt scale", "Survey"],
    "movement": ["IN", "OUT", "ADJUST", "SURVEY"],
    "stream": ["Feed", "Concentrate", "Bullion", "Tailings", "Other"],
}


@dataclass(frozen=True)
class Column:
    """One column of a production table."""

    name: str
    kind: str                      # date, code, text, number, int
    required: bool = False
    unit: str = ""
    minimum: float | None = None
    maximum: float | None = None
    codes: str | None = None       # name of the code list for kind == "code"
    description: str = ""


@dataclass(frozen=True)
class TableSpec:
    """A production table: its columns, whether it carries grade columns, and who fills it."""

    name: str
    title: str
    filled_by: str
    frequency: str
    purpose: str
    columns: tuple[Column, ...]
    grades: bool = False
    rules: tuple[str, ...] = ()

    def column(self, name: str) -> Column | None:
        return next((c for c in self.columns if c.name == name), None)


_T = "t"
TABLES: dict[str, TableSpec] = {
    "movements": TableSpec(
        "movements", "Truck movements", "Mining / dispatch", "Every shift",
        "Tonnes moved from each source (bench, stope, stockpile) to each destination (crusher, ROM pad, stockpile, "
        "waste dump). Used for mined tonnes, stockpile additions and reconciliation.",
        (
            Column("date", "date", True, description="Shift date"),
            Column("shift", "code", True, codes="shift", description="Shift"),
            Column("source_type", "code", True, codes="source_type", description="Where the material came from"),
            Column("source_id", "text", True, description="Source name, e.g. bench-block 1240_B03 or polygon ORE-01"),
            Column("destination_type", "code", True, codes="destination_type", description="Where it went"),
            Column("destination_id", "text", True, description="Destination name, e.g. CR01, SP-LG, WD-North"),
            Column("material_class", "code", True, codes="material_class", description="Ore class or waste"),
            Column("loads", "int", unit="loads", minimum=0, description="Number of truck loads"),
            Column("tonnes_basis", "code", codes="tonnes_basis", description="How the tonnes were measured"),
            Column("tonnes_wet", "number", unit=_T, minimum=0, description="Wet tonnes"),
            Column("moisture_pct", "number", unit="%", minimum=0, maximum=100, description="Moisture, % of wet mass"),
            Column("tonnes_dry", "number", unit=_T, minimum=0,
                   description="Dry tonnes (leave empty if wet tonnes and moisture are given)"),
            Column("truck_id", "text", description="Truck or fleet number"),
            Column("comment", "text", description="Free text"),
        ),
        rules=("Give tonnes_dry, or tonnes_wet with moisture_pct.",
               "One row per source, destination and material class per shift; loads may be summed."),
    ),
    "stockpile": TableSpec(
        "stockpile", "Stockpile movements", "Mine geology / survey", "Every movement or daily",
        "Additions (IN), reclaims (OUT), corrections (ADJUST) and survey counts (SURVEY) per stockpile. MineGeo keeps "
        "the running balance and grade; reclaimed material gets the stockpile's average grade.",
        (
            Column("date", "date", True, description="Movement date"),
            Column("stockpile_id", "text", True, description="Stockpile name, e.g. SP-LG"),
            Column("movement", "code", True, codes="movement", description="IN, OUT, ADJUST or SURVEY"),
            Column("counterpart_id", "text", description="Source for IN, destination for OUT"),
            Column("material_class", "code", codes="material_class", description="Ore class"),
            Column("tonnes_dry", "number", unit=_T,
                   description="Dry tonnes moved; for SURVEY the surveyed total; ADJUST may be negative"),
            Column("volume_m3", "number", unit="m3", minimum=0, description="Surveyed volume (SURVEY rows)"),
            Column("density_t_m3", "number", unit="t/m3", minimum=0.5, maximum=6,
                   description="Dry bulk density for the surveyed volume"),
            Column("comment", "text", description="Free text"),
        ),
        grades=True,
        rules=("IN rows need grades (from the grade-control model or the polygon).",
               "Leave grades empty on OUT rows: MineGeo assigns the stockpile's average grade.",
               "SURVEY rows give the surveyed total: tonnes_dry, or volume_m3 with density_t_m3."),
    ),
    "mill_feed": TableSpec(
        "mill_feed", "Mill feed", "Process plant", "Every shift or day",
        "Tonnes fed to the plant (weightometer) and the assayed head grade. Used as the mill stage in "
        "reconciliation (F2, F3).",
        (
            Column("date", "date", True, description="Production date"),
            Column("shift", "code", codes="shift", description="Shift (empty for daily totals)"),
            Column("feed_source", "text", description="ROM, stockpile name or blend"),
            Column("tonnes_wet", "number", unit=_T, minimum=0, description="Wet tonnes (weightometer)"),
            Column("moisture_pct", "number", unit="%", minimum=0, maximum=100, description="Moisture, % of wet mass"),
            Column("tonnes_dry", "number", unit=_T, minimum=0,
                   description="Dry tonnes (leave empty if wet tonnes and moisture are given)"),
            Column("operating_hours", "number", unit="h", minimum=0, maximum=24, description="Plant running hours"),
            Column("sample_id", "text", description="Head-grade sample number"),
            Column("comment", "text", description="Free text"),
        ),
        grades=True,
        rules=("Give tonnes_dry, or tonnes_wet with moisture_pct.",
               "Head grades are assayed values for the same tonnes."),
    ),
    "met_balance": TableSpec(
        "met_balance", "Metallurgical balance", "Process plant / metallurgy", "Monthly",
        "Feed, products (concentrates or bullion) and tailings for one period. MineGeo calculates the recovery of "
        "each element into each product and checks that feed metal equals products plus tailings.",
        (
            Column("period_start", "date", True, description="First day of the period"),
            Column("period_end", "date", True, description="Last day of the period"),
            Column("stream", "code", True, codes="stream", description="Feed, Concentrate, Bullion, Tailings, Other"),
            Column("product", "text", description="Product name, e.g. Cu concentrate (needed for products)"),
            Column("tonnes_dry", "number", True, unit=_T, minimum=0, description="Dry tonnes of the stream"),
            Column("source_document", "text", description="Report the numbers come from"),
            Column("comment", "text", description="Free text"),
        ),
        grades=True,
        rules=("Exactly one Feed row per period; add a Tailings row so the balance can be checked.",
               "Grades in the same units as the column names (g/t or %)."),
    ),
}


def grade_columns(columns: Iterable[str]) -> dict[str, str]:
    """Grade columns among ``columns`` and their units, e.g. ``{"Au_gpt": "g/t", "Cu_pct": "%"}``."""
    out = {}
    for c in columns:
        m = GRADE_RE.match(str(c))
        if m:
            out[str(c)] = SUFFIX_UNIT[m.group(2)]
    return out


def grade_column_name(element: str, unit: str) -> str:
    """Column name for an element and unit, e.g. ``("Cu", "%")`` -> ``Cu_pct``.

    Raises:
        ValueError: the element is not a chemical symbol or the unit is unknown.
    """
    if unit not in UNIT_SUFFIX:
        raise ValueError(f"unknown grade unit {unit!r}; use one of {sorted(UNIT_SUFFIX)}")
    name = f"{element}_{UNIT_SUFFIX[unit]}"
    if not GRADE_RE.match(name):
        raise ValueError(f"{element!r} is not a chemical symbol such as Au or Cu")
    return name


@dataclass
class TableCheck:
    """A checked production table: cleaned rows (``row`` = row number in the file) and the issues found."""

    table: str
    data: pd.DataFrame
    issues: pd.DataFrame = field(default_factory=pd.DataFrame)

    @property
    def held_rows(self) -> set[int]:
        if self.issues.empty:
            return set()
        err = self.issues[self.issues.level == "error"]
        if err.row.isna().any():               # a file-level error holds every row
            return set(self.data["row"])
        return set(err.row.astype(int))

    @property
    def ready(self) -> pd.DataFrame:
        return self.data[~self.data["row"].isin(self.held_rows)].reset_index(drop=True)

    @property
    def held(self) -> pd.DataFrame:
        return self.data[self.data["row"].isin(self.held_rows)].reset_index(drop=True)

    def summary(self) -> pd.DataFrame:
        """Issue counts per level and check."""
        if self.issues.empty:
            return pd.DataFrame(columns=["level", "check", "count"])
        return (self.issues.groupby(["level", "check"]).size().rename("count").reset_index()
                .sort_values(["level", "count"], ascending=[True, False]))


def _empty(v) -> bool:
    return v is None or (isinstance(v, float) and np.isnan(v)) or v is pd.NaT or (
        isinstance(v, str) and v.strip() == "")


def _to_date(v):
    if isinstance(v, (pd.Timestamp, dt.datetime)):
        return pd.Timestamp(v).normalize()
    if isinstance(v, dt.date):
        return pd.Timestamp(v)
    s = str(v).strip()
    for f in DATE_FORMATS:
        try:
            return pd.Timestamp(dt.datetime.strptime(s, f)).normalize()
        except ValueError:
            continue
    return None


def _to_number(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float, np.integer, np.floating)):
        return float(v)
    try:
        return float(str(v).strip().replace(",", ""))
    except ValueError:
        return None


def check_table(df: pd.DataFrame, table: str, codes: Mapping[str, Iterable[str]] | None = None,
                first_row: int = 1) -> TableCheck:
    """Check and clean one production table.

    Args:
        df: the rows as read from the template (read with ``dtype=object`` to keep codes and dates exact).
        table: ``movements``, ``stockpile``, ``mill_feed`` or ``met_balance``.
        codes: allowed codes per list; defaults to :data:`DEFAULT_CODES` (a template's ``Lists`` sheet overrides).
        first_row: number given to the first data row in messages (2 for a sheet with one header row).

    Returns:
        Cleaned rows (dates as timestamps, numbers as floats, dry tonnes filled) and the issues.

    Raises:
        KeyError: unknown table name.
    """
    if table not in TABLES:
        raise KeyError(f"unknown table {table!r}; use one of {sorted(TABLES)}")
    spec = TABLES[table]
    allowed = {k: [str(c) for c in v] for k, v in {**DEFAULT_CODES, **(codes or {})}.items()}
    issues: list[dict] = []

    def add(level, check, message, row=None, column=None, value=None):
        issues.append({"row": row, "column": column, "value": value, "level": level, "check": check,
                       "message": message})

    data = df.copy()
    data.columns = [str(c).strip() for c in data.columns]
    data = data.loc[:, [c for c in data.columns if not c.startswith("Unnamed")]]
    data = data[~data.apply(lambda r: all(_empty(v) for v in r), axis=1)].reset_index(drop=True)
    data = data.drop(columns="row", errors="ignore")      # a table checked before is re-numbered, not refused
    data.insert(0, "row", range(first_row, first_row + len(data)))

    grades = grade_columns(data.columns) if spec.grades else {}
    known = {c.name for c in spec.columns} | set(grades) | {"row"}
    for c in data.columns:
        if c not in known:
            add("warning", "unknown_column", f"column {c!r} is not part of the {table} table and is ignored",
                column=c)
    for col in spec.columns:
        if col.required and col.name not in data.columns:
            add("error", "missing_column", f"required column {col.name!r} is missing; no row can be used",
                column=col.name)
        elif col.name not in data.columns:
            data[col.name] = None
    if spec.grades and not grades:
        add("warning", "no_grade_columns", "no grade columns such as Au_gpt or Cu_pct were found")

    for col in spec.columns:
        if col.name not in data.columns:
            continue
        values = []
        for r, v in zip(data["row"], data[col.name]):
            if _empty(v):
                if col.required:
                    add("error", "missing_value", f"{col.name} is empty", r, col.name)
                values.append(np.nan if col.kind in ("number", "int") else None)
                continue
            if col.kind == "date":
                d = _to_date(v)
                if d is None:
                    add("error", "bad_date", f"{col.name} {v!r} is not a date (use dd/mm/yyyy)", r, col.name, v)
                values.append(d)
            elif col.kind in ("number", "int"):
                x = _to_number(v)
                if x is None:
                    add("error", "not_number", f"{col.name} {v!r} is not a number", r, col.name, v)
                    values.append(np.nan)
                    continue
                if col.kind == "int" and not float(x).is_integer():
                    add("error", "not_whole_number", f"{col.name} {v!r} must be a whole number", r, col.name, v)
                if (col.minimum is not None and x < col.minimum) or (col.maximum is not None and x > col.maximum):
                    add("error", "out_of_range",
                        f"{col.name} {x:g} is outside {col.minimum if col.minimum is not None else '-inf'}"
                        f" to {col.maximum if col.maximum is not None else 'inf'} {col.unit}".rstrip(),
                        r, col.name, v)
                values.append(x)
            elif col.kind == "code":
                s = str(v).strip()
                ok = allowed.get(col.codes or "", [])
                if s not in ok:
                    near = next((c for c in ok if c.lower() == s.lower()), None)
                    hint = f" (did you mean {near!r}? codes are case-sensitive)" if near else ""
                    add("error", "unknown_code", f"{col.name} {s!r} is not in the {col.codes} list{hint}",
                        r, col.name, v)
                values.append(s)
            else:
                values.append(str(v).strip())
        data[col.name] = pd.Series(values, index=data.index, dtype=object)
        if col.kind in ("number", "int"):
            data[col.name] = pd.to_numeric(data[col.name], errors="coerce")
        elif col.kind == "date":
            data[col.name] = pd.to_datetime(data[col.name], errors="coerce")

    for g, unit in grades.items():
        vals = []
        for r, v in zip(data["row"], data[g]):
            if _empty(v):
                vals.append(np.nan)
                continue
            x = _to_number(v)
            if x is None:
                add("error", "not_number", f"{g} {v!r} is not a number", r, g, v)
            elif x < 0 or (unit == "%" and x > 100):
                add("error", "out_of_range", f"{g} {x:g} {unit} is not a possible grade", r, g, v)
            vals.append(np.nan if x is None else x)
        data[g] = pd.to_numeric(pd.Series(vals, index=data.index), errors="coerce")

    _table_rules(spec, data, grades, add)
    return TableCheck(table, data, pd.DataFrame(issues, columns=["row", "column", "value", "level", "check",
                                                                 "message"]))


def _fill_dry(data: pd.DataFrame, add, *, check_wet_above_dry: bool) -> None:
    for i, r in data.iterrows():
        wet, moist, dry = r["tonnes_wet"], r["moisture_pct"], r["tonnes_dry"]
        if pd.notna(dry):
            if pd.notna(wet) and pd.notna(moist):
                calc = wet * (1 - moist / 100)
                if calc > 0 and abs(dry - calc) / calc > 0.01:
                    add("warning", "dry_wet_mismatch",
                        f"tonnes_dry {dry:g} differs from wet x (1 - moisture) = {calc:.1f} by more than 1 %",
                        r["row"], "tonnes_dry", dry)
            if check_wet_above_dry and pd.notna(wet) and dry > wet:
                add("error", "dry_above_wet", f"tonnes_dry {dry:g} is more than tonnes_wet {wet:g}",
                    r["row"], "tonnes_dry", dry)
        elif pd.notna(wet) and pd.notna(moist):
            data.at[i, "tonnes_dry"] = wet * (1 - moist / 100)
            add("info", "dry_filled", f"tonnes_dry = {wet:g} x (1 - {moist:g} / 100) = {data.at[i, 'tonnes_dry']:.1f}",
                r["row"], "tonnes_dry")
        elif pd.notna(wet):
            add("error", "moisture_missing", "tonnes_wet is given without moisture_pct, so dry tonnes are unknown",
                r["row"], "moisture_pct")
        else:
            add("error", "missing_tonnes", "give tonnes_dry, or tonnes_wet with moisture_pct", r["row"], "tonnes_dry")


def _table_rules(spec: TableSpec, data: pd.DataFrame, grades: dict[str, str], add) -> None:
    if spec.name == "movements":
        _fill_dry(data, add, check_wet_above_dry=True)
        same = data["source_id"].notna() & (data["source_id"] == data["destination_id"])
        for r in data.loc[same, "row"]:
            add("warning", "same_source_destination", "source_id and destination_id are the same", r, "source_id")

    elif spec.name == "mill_feed":
        _fill_dry(data, add, check_wet_above_dry=True)
        if grades:
            no_grade = data[list(grades)].isna().all(axis=1)
            for r in data.loc[no_grade, "row"]:
                add("warning", "no_head_grade", "no head grade on this row; its tonnes count without metal", r)

    elif spec.name == "stockpile":
        for i, r in data.iterrows():
            mv, t = r["movement"], r["tonnes_dry"]
            if pd.isna(t):
                if mv == "SURVEY" and pd.notna(r["volume_m3"]) and pd.notna(r["density_t_m3"]):
                    data.at[i, "tonnes_dry"] = r["volume_m3"] * r["density_t_m3"]
                    add("info", "survey_tonnes_filled",
                        f"tonnes_dry = {r['volume_m3']:g} m3 x {r['density_t_m3']:g} t/m3 = "
                        f"{data.at[i, 'tonnes_dry']:.1f}", r["row"], "tonnes_dry")
                else:
                    add("error", "missing_tonnes", "tonnes_dry is empty", r["row"], "tonnes_dry")
            elif t < 0 and mv != "ADJUST":
                add("error", "negative_tonnes", f"tonnes_dry {t:g} is negative; only ADJUST rows may be negative",
                    r["row"], "tonnes_dry", t)
            if grades and mv == "IN" and r[list(grades)].isna().all():
                add("warning", "no_grade_on_addition", "IN row without grades: the stockpile grade becomes unknown",
                    r["row"])
            if grades and mv == "OUT" and r[list(grades)].notna().any():
                add("info", "grades_ignored", "grades on OUT rows are replaced by the stockpile average grade",
                    r["row"])

    elif spec.name == "met_balance":
        for _, r in data.iterrows():
            if pd.notna(r["period_start"]) and pd.notna(r["period_end"]) and r["period_end"] < r["period_start"]:
                add("error", "period_order", "period_end is before period_start", r["row"], "period_end")
            if r["stream"] in ("Concentrate", "Bullion") and _empty(r["product"]):
                add("warning", "product_missing", "give the product name for concentrate and bullion rows",
                    r["row"], "product")
        for (s, e), g in data.groupby(["period_start", "period_end"], dropna=True):
            n_feed = int((g["stream"] == "Feed").sum())
            label = f"{s:%d/%m/%Y}-{e:%d/%m/%Y}"
            if n_feed != 1:
                for r in g["row"]:
                    add("error", "feed_rows", f"period {label} has {n_feed} Feed rows; it needs exactly one", r,
                        "stream")
            if not (g["stream"] == "Tailings").any():
                add("warning", "no_tailings", f"period {label} has no Tailings row; the balance cannot be closed",
                    int(g["row"].iloc[0]), "stream")
