"""Excel templates for the production tables, and reading a filled template back.

Each template has four sheets:

- ``Read me``: what the table is for, who fills it, the rules, and every column with its unit and allowed values.
- ``Data``: the empty table to fill, with drop-down lists for codes and range checks on numbers and dates.
- ``Example``: a few synthetic rows showing a correct fill.
- ``Lists``: the allowed codes. A site may add its own codes under each list; :func:`read_template` uses them.

The table name is stored in the workbook properties, so :func:`read_template` knows which checks to run.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from pathlib import Path

import pandas as pd

from minegeo.production.tables import (
    DEFAULT_CODES,
    DEFAULT_ELEMENTS,
    TABLES,
    TableCheck,
    check_table,
    grade_column_name,
)

DATA_ROWS = 5000          # rows prepared with drop-downs and checks
LIST_ROWS = 50            # room for site codes under each list
SUBJECT_PREFIX = "minegeo:"

_REQUIRED_FILL = "0F6E56"
_OPTIONAL_FILL = "5F5E5A"
_GRADE_FILL = "185FA5"
_D = dt.date

# synthetic example rows; grade values are looked up by element, so other element choices simply stay empty
_EXAMPLES: dict[str, list[dict]] = {
    "movements": [
        dict(date=_D(2026, 1, 5), shift="Day", source_type="Bench", source_id="1240_B03", destination_type="Crusher",
             destination_id="CR01", material_class="HG", loads=42, tonnes_basis="Truck factor", tonnes_dry=3780,
             truck_id="Fleet A"),
        dict(date=_D(2026, 1, 5), shift="Day", source_type="Bench", source_id="1240_B03",
             destination_type="Stockpile", destination_id="SP-LG", material_class="LG", loads=18,
             tonnes_basis="Truck factor", tonnes_dry=1620, truck_id="Fleet A"),
        dict(date=_D(2026, 1, 5), shift="Day", source_type="Bench", source_id="1240_B04",
             destination_type="Waste dump", destination_id="WD-North", material_class="Waste", loads=95,
             tonnes_basis="Truck factor", tonnes_dry=8550, truck_id="Fleet B"),
        dict(date=_D(2026, 1, 5), shift="Night", source_type="Stockpile", source_id="SP-LG",
             destination_type="Crusher", destination_id="CR01", material_class="LG", loads=11,
             tonnes_basis="Weighbridge", tonnes_wet=1000, moisture_pct=4.0,
             comment="dry tonnes left empty: MineGeo fills them from wet tonnes and moisture"),
    ],
    "stockpile": [
        dict(date=_D(2026, 1, 5), stockpile_id="SP-LG", movement="IN", counterpart_id="1240_B03",
             material_class="LG", tonnes_dry=1620, Au=0.62, Ag=7.5, Cu=0.31, Zn=1.10, Pb=0.18),
        dict(date=_D(2026, 1, 6), stockpile_id="SP-LG", movement="IN", counterpart_id="1240_B05",
             material_class="LG", tonnes_dry=2400, Au=0.48, Ag=6.0, Cu=0.27, Zn=0.95, Pb=0.15),
        dict(date=_D(2026, 1, 6), stockpile_id="SP-LG", movement="OUT", counterpart_id="CR01",
             material_class="LG", tonnes_dry=960, comment="grades left empty: MineGeo assigns the average grade"),
        dict(date=_D(2026, 1, 31), stockpile_id="SP-LG", movement="SURVEY", volume_m3=1450, density_t_m3=2.1,
             comment="month-end survey; tonnes filled from volume x density"),
    ],
    "mill_feed": [
        dict(date=_D(2026, 1, 5), shift="Day", feed_source="ROM", tonnes_wet=2100, moisture_pct=3.5,
             operating_hours=11.5, sample_id="HF-0105-D", Au=1.15, Ag=12.4, Cu=0.88, Zn=2.35, Pb=0.31),
        dict(date=_D(2026, 1, 5), shift="Night", feed_source="ROM + SP-LG", tonnes_wet=2050, moisture_pct=3.8,
             operating_hours=11.0, sample_id="HF-0105-N", Au=0.98, Ag=11.1, Cu=0.79, Zn=2.10, Pb=0.28),
        dict(date=_D(2026, 1, 6), shift="Day", feed_source="ROM", tonnes_dry=2010, operating_hours=12.0,
             sample_id="HF-0106-D", Au=1.21, Ag=12.9, Cu=0.91, Zn=2.44, Pb=0.33),
    ],
    "met_balance": [
        dict(period_start=_D(2026, 1, 1), period_end=_D(2026, 1, 31), stream="Feed", tonnes_dry=120000,
             Au=1.10, Ag=12.0, Cu=0.85, Zn=2.40, Pb=0.30, source_document="Monthly plant report Jan"),
        dict(period_start=_D(2026, 1, 1), period_end=_D(2026, 1, 31), stream="Concentrate", product="Cu concentrate",
             tonnes_dry=3500, Au=20.0, Ag=150.0, Cu=25.0, Zn=3.0, Pb=1.0, source_document="Monthly plant report Jan"),
        dict(period_start=_D(2026, 1, 1), period_end=_D(2026, 1, 31), stream="Concentrate", product="Zn concentrate",
             tonnes_dry=4300, Au=1.5, Ag=60.0, Cu=1.2, Zn=52.0, Pb=1.5, source_document="Monthly plant report Jan"),
        dict(period_start=_D(2026, 1, 1), period_end=_D(2026, 1, 31), stream="Tailings", tonnes_dry=112200,
             Au=0.45, Ag=5.6, Cu=0.10, Zn=0.45, Pb=0.23, source_document="Monthly plant report Jan"),
    ],
}


def template_columns(table: str, elements: Sequence[tuple[str, str]] = DEFAULT_ELEMENTS) -> list[str]:
    """Column headers of a template: the table's columns with the grade columns before ``comment``."""
    spec = TABLES[table]
    names = [c.name for c in spec.columns]
    if not spec.grades:
        return names
    grades = [grade_column_name(e, u) for e, u in elements]
    cut = names.index("comment") if "comment" in names else len(names)
    return names[:cut] + grades + names[cut:]


def write_template(table: str, path: str | Path, *, elements: Sequence[tuple[str, str]] = DEFAULT_ELEMENTS,
                   codes: Mapping[str, Sequence[str]] | None = None, example: bool = True) -> Path:
    """Write the Excel template for one production table.

    Args:
        table: ``movements``, ``stockpile``, ``mill_feed`` or ``met_balance``.
        path: ``.xlsx`` file to write.
        elements: ``(element, unit)`` pairs for the grade columns, e.g. ``[("Au", "g/t"), ("Cu", "%")]``.
        codes: replace or add code lists (``{"material_class": [...]}``).
        example: include the ``Example`` sheet.

    Returns:
        The path written.

    Raises:
        KeyError: unknown table.
        ValueError: an element or unit that cannot be a grade column.
    """
    from openpyxl import Workbook
    from openpyxl.comments import Comment
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    if table not in TABLES:
        raise KeyError(f"unknown table {table!r}; use one of {sorted(TABLES)}")
    spec = TABLES[table]
    lists = {**DEFAULT_CODES, **{k: list(v) for k, v in (codes or {}).items()}}
    headers = template_columns(table, elements)
    grade_units = {grade_column_name(e, u): u for e, u in elements} if spec.grades else {}
    used_lists = [c.codes for c in spec.columns if c.kind == "code"]

    wb = Workbook()
    wb.properties.subject = SUBJECT_PREFIX + table
    wb.properties.title = f"MineGeo {spec.title} template"
    bold = Font(bold=True)
    white = Font(bold=True, color="FFFFFF")
    wrap = Alignment(wrap_text=True, vertical="top")

    # Read me
    rm = wb.active
    rm.title = "Read me"
    rm["A1"] = f"MineGeo template: {spec.title}"
    rm["A1"].font = Font(bold=True, size=14)
    info = [("Purpose", spec.purpose), ("Filled by", spec.filled_by), ("How often", spec.frequency),
            ("How to fill", "Type or paste rows into the Data sheet, one row per record, starting at row 2. Do not "
                            "rename, move or delete the header row. Use the drop-down lists for codes. Dates as "
                            "dd/mm/yyyy. Leave unknown values empty: an empty cell is never read as zero."),
            ("Site codes", "To use your own codes (a new stockpile class, a new destination type ...), add them "
                           "under the right list in the Lists sheet. MineGeo reads the codes from this file."),
            ("Check", f"Run: minegeo prod-check <this file> --out <folder>   (table: {table})")]
    for i, rule in enumerate(spec.rules, 1):
        info.append((f"Rule {i}", rule))
    r = 3
    for k, v in info:
        rm.cell(r, 1, k).font = bold
        rm.cell(r, 2, v).alignment = wrap
        rm.merge_cells(start_row=r, start_column=2, end_row=r, end_column=5)
        rm.row_dimensions[r].height = 15 * max(1, len(v) // 120 + 1)
        r += 1
    r += 1
    for j, h in enumerate(["Column", "Required", "Unit", "Allowed values or range", "Description"], 1):
        c = rm.cell(r, j, h)
        c.font = white
        c.fill = PatternFill("solid", fgColor=_OPTIONAL_FILL)
    for name in headers:
        r += 1
        col = spec.column(name)
        if col is None:   # grade column
            unit = grade_units[name]
            row = [name, "no", unit, ">= 0" + (" and <= 100" if unit == "%" else ""),
                   f"Grade of {name.split('_')[0]} in {unit}"]
        else:
            if col.kind == "code":
                allowed = ", ".join(lists.get(col.codes or "", [])) + "  (list: " + str(col.codes) + ")"
            elif col.kind == "date":
                allowed = "date, dd/mm/yyyy"
            elif col.kind in ("number", "int"):
                lo = "" if col.minimum is None else f">= {col.minimum:g}"
                hi = "" if col.maximum is None else f"<= {col.maximum:g}"
                allowed = " and ".join(s for s in (lo, hi) if s) or "any number"
                if col.kind == "int":
                    allowed += ", whole number"
            else:
                allowed = "text"
            row = [name, "yes" if col.required else "no", col.unit, allowed, col.description]
        for j, v in enumerate(row, 1):
            rm.cell(r, j, v).alignment = wrap
    for letter, width in zip("ABCDE", (18, 10, 8, 42, 70)):
        rm.column_dimensions[letter].width = width

    # Lists
    ls = wb.create_sheet("Lists")
    list_ranges = {}
    for j, name in enumerate(used_lists, 1):
        letter = get_column_letter(j)
        ls.cell(1, j, name).font = bold
        for i, code in enumerate(lists.get(name, []), 2):
            ls.cell(i, j, code)
        ls.column_dimensions[letter].width = max(16, len(name) + 4)
        list_ranges[name] = f"Lists!${letter}$2:${letter}${LIST_ROWS + 1}"

    def table_sheet(title: str, rows: list[dict] | None):
        ws = wb.create_sheet(title)
        for j, name in enumerate(headers, 1):
            c = ws.cell(1, j, name)
            col = spec.column(name)
            fill = _GRADE_FILL if col is None else (_REQUIRED_FILL if col.required else _OPTIONAL_FILL)
            c.font = white
            c.fill = PatternFill("solid", fgColor=fill)
            c.alignment = Alignment(horizontal="center")
            desc = (f"Grade in {grade_units[name]}" if col is None else
                    f"{col.description}{' [' + col.unit + ']' if col.unit else ''}"
                    f"{' - required' if col.required else ''}")
            c.comment = Comment(desc, "MineGeo")
            letter = get_column_letter(j)
            ws.column_dimensions[letter].width = max(12, len(name) + 3)
            fmt = None
            if col is not None and col.kind == "date":
                fmt = "dd/mm/yyyy"
            elif col is None:
                fmt = "0.000"
            elif col.kind == "int":
                fmt = "0"
            elif col.kind == "number":
                fmt = "#,##0.0" if col.unit in ("t", "m3") else "0.00"
            if fmt:
                for i in range(2, (len(rows) if rows else DATA_ROWS) + 2):
                    ws.cell(i, j).number_format = fmt
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}1"
        if rows:
            for i, rec in enumerate(rows, 2):
                for j, name in enumerate(headers, 1):
                    key = name.split("_")[0] if name in grade_units else name
                    v = rec.get(key)
                    if v is not None:
                        ws.cell(i, j, v)
        return ws

    data = table_sheet("Data", None)
    last = DATA_ROWS + 1
    for j, name in enumerate(headers, 1):
        letter = get_column_letter(j)
        col = spec.column(name)
        ref = f"{letter}2:{letter}{last}"
        dv = None
        if col is None:
            hi = 100 if grade_units[name] == "%" else 1e9
            dv = DataValidation(type="decimal", operator="between", formula1="0", formula2=str(hi))
            dv.error = f"{name} must be a grade between 0 and {hi:g}"
        elif col.kind == "code":
            dv = DataValidation(type="list", formula1=f"={list_ranges[col.codes]}")
            dv.error = f"Pick a value from the {col.codes} list (add site codes in the Lists sheet)"
        elif col.kind == "date":
            dv = DataValidation(type="date", operator="greaterThan", formula1="DATE(2000,1,1)")
            dv.error = "Enter a date (dd/mm/yyyy)"
        elif col.kind in ("number", "int"):
            lo = -1e12 if col.minimum is None else col.minimum
            hi = 1e12 if col.maximum is None else col.maximum
            dv = DataValidation(type="whole" if col.kind == "int" else "decimal", operator="between",
                                formula1=str(lo), formula2=str(hi))
            dv.error = f"{name} must be a {'whole ' if col.kind == 'int' else ''}number between {lo:g} and {hi:g}"
        if dv is not None:
            dv.errorTitle = "MineGeo check"
            dv.showErrorMessage = True
            dv.allow_blank = True
            data.add_data_validation(dv)
            dv.add(ref)

    if example:
        ex = table_sheet("Example", _EXAMPLES.get(table, []))
        ex.sheet_properties.tabColor = "BA7517"
    wb.move_sheet("Lists", offset=len(wb.sheetnames))
    wb.active = wb.sheetnames.index("Data")

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def read_template(path: str | Path, table: str | None = None, sheet: str = "Data") -> TableCheck:
    """Read a filled template and check it.

    Args:
        path: the ``.xlsx`` file.
        table: table name; read from the workbook properties when omitted.
        sheet: sheet to read (``Data``; ``Example`` to try the example rows).

    Returns:
        The checked table; row numbers in issues are Excel row numbers.

    Raises:
        ValueError: the table cannot be determined.
    """
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=False, data_only=True)
    subject = wb.properties.subject or ""
    if table is None:
        if not subject.startswith(SUBJECT_PREFIX):
            raise ValueError("this file is not a MineGeo template; pass the table name")
        table = subject[len(SUBJECT_PREFIX):]
    codes = {}
    if "Lists" in wb.sheetnames:
        ws = wb["Lists"]
        for col in ws.iter_cols(values_only=True):
            if col and col[0]:
                codes[str(col[0]).strip()] = [str(v).strip() for v in col[1:] if v is not None and str(v).strip()]
    ws = wb[sheet]
    rows = list(ws.iter_rows(values_only=True))
    wb.close()
    if not rows:
        return check_table(pd.DataFrame(), table, codes, first_row=2)
    header = [str(h).strip() if h is not None else f"Unnamed: {i}" for i, h in enumerate(rows[0])]
    df = pd.DataFrame(rows[1:], columns=header, dtype=object)
    return check_table(df, table, codes, first_row=2)
