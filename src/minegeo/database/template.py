"""Excel import templates built from a database profile, so a filled sheet can be checked and loaded as it is.

The ``Data`` sheet has the table's own column names (only columns the user supplies), drop-down lists from the
profile's code lists, and type and length checks. ``Read me`` lists every column with its type, whether it is
required, its code table and any site note. ``Lists`` holds the codes. An optional ``Example`` sheet shows a
filled row.

Workflow: fill ``Data`` -> ``minegeo db-check <file> --profile <profile> --table <table> --out <folder>`` ->
load the ``_ready.csv`` it writes with the database's own import tool.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

from minegeo.database.check import DATE_TYPES, NUMERIC_TYPES

DATA_ROWS = 5000
SUBJECT_PREFIX = "minegeo-db:"
_REQUIRED_FILL = "0F6E56"
_OPTIONAL_FILL = "5F5E5A"
_WHOLE = {"int", "bigint", "smallint", "tinyint"}


def template_columns(profile: dict, table: str, exclude: Iterable[str] = ()) -> list[str]:
    """Columns a user supplies for ``table``, in table order, without the ``exclude`` names."""
    cols = profile["tables"][table]["columns"]
    skip = set(exclude)
    return [c for c, i in sorted(cols.items(), key=lambda kv: kv[1]["position"]) if i["supply"] and c not in skip]


def _describe(info: dict) -> str:
    t = info["type"]
    if info.get("max_length"):
        return f"{t}({info['max_length']})"
    if t in ("decimal", "numeric") and info.get("precision") is not None:
        return f"{t}({info['precision']},{info.get('scale') or 0})"
    return t


def write_import_template(profile: dict, table: str, path: str | Path, *, exclude: Iterable[str] = (),
                          notes: Mapping[str, str] | None = None, example_rows: Sequence[Mapping] | None = None,
                          title: str = "", max_list: int = 5000) -> Path:
    """Write an Excel import template for one table of a profile.

    Args:
        profile: profile from :func:`minegeo.database.build_profile` or :func:`load_profile`.
        table: table to build the template for.
        path: ``.xlsx`` file to write.
        exclude: columns to leave out (e.g. audit columns the database fills).
        notes: ``{column: note}`` shown in ``Read me`` and the header comment.
        example_rows: rows for the ``Example`` sheet (``{column: value}``).
        title: text for the ``Read me`` heading (defaults to the table name).
        max_list: longest code list turned into a drop-down.

    Returns:
        The path written.

    Raises:
        KeyError: the table is not in the profile.
    """
    from openpyxl import Workbook
    from openpyxl.comments import Comment
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    if table not in profile["tables"]:
        raise KeyError(f"table {table!r} is not in the profile")
    spec = profile["tables"][table]
    cols = spec["columns"]
    codes = profile.get("codes", {})
    notes = dict(notes or {})
    headers = template_columns(profile, table, exclude)

    wb = Workbook()
    wb.properties.subject = SUBJECT_PREFIX + table
    wb.properties.title = f"{table} import template"
    bold, white = Font(bold=True), Font(bold=True, color="FFFFFF")
    wrap = Alignment(wrap_text=True, vertical="top")

    rm = wb.active
    rm.title = "Read me"
    rm["A1"] = title or f"Import template: {table}"
    rm["A1"].font = Font(bold=True, size=14)
    info_rows = [
        ("Table", table),
        ("Primary key", ", ".join(spec.get("primary_key", [])) or "none"),
        ("How to fill", "One row per record in the Data sheet, from row 2. Do not rename or move the header row. "
                        "Green headers are required. Use the drop-down lists; leave unknown values empty."),
        ("Check", f"minegeo db-check <this file> --profile <profile.yaml> --table {table} --out <folder>"),
        ("Import", "Load the <file>_ready.csv written by db-check with the database import tool. Held rows and "
                   "the reasons are in _held.csv and _issues.csv."),
        ("Profile built", f"{profile.get('built', '')} {profile.get('source', '')}".strip()),
    ]
    r = 3
    for k, v in info_rows:
        rm.cell(r, 1, k).font = bold
        rm.cell(r, 2, v).alignment = wrap
        rm.merge_cells(start_row=r, start_column=2, end_row=r, end_column=6)
        r += 1
    r += 1
    for j, h in enumerate(["Column", "Required", "Type", "Code table", "Allowed codes", "Note"], 1):
        c = rm.cell(r, j, h)
        c.font = white
        c.fill = PatternFill("solid", fgColor=_OPTIONAL_FILL)

    ls = wb.create_sheet("Lists")
    list_ref: dict[str, str] = {}
    for name in headers:
        key = cols[name].get("lookup")
        if not key or key in list_ref:
            continue
        allowed = codes.get(key)
        if not allowed or len(allowed) > max_list:
            continue
        j = len(list_ref) + 1
        letter = get_column_letter(j)
        ls.cell(1, j, key).font = bold
        for i, code in enumerate(allowed, 2):
            ls.cell(i, j, code)
        ls.column_dimensions[letter].width = max(14, min(40, max(len(str(a)) for a in allowed) + 2))
        list_ref[key] = f"Lists!${letter}$2:${letter}${len(allowed) + 1}"

    for name in headers:
        r += 1
        info = cols[name]
        key = info.get("lookup", "")
        allowed = codes.get(key) if key else None
        if not key:
            shown = ""
        elif allowed is None:
            shown = "too many to list; checked against the database code table"
        elif not allowed:
            shown = "NONE REGISTERED YET - add codes to the code table before importing"
        else:
            shown = ", ".join(map(str, allowed[:30])) + (f" ... ({len(allowed)} codes, see Lists)" if len(allowed) > 30
                                                         else "")
        row = [name, "yes" if info["required"] else "no", _describe(info), key, shown, notes.get(name, "")]
        for j, v in enumerate(row, 1):
            rm.cell(r, j, v).alignment = wrap
    for letter, width in zip("ABCDEF", (26, 9, 16, 30, 50, 60)):
        rm.column_dimensions[letter].width = width

    def sheet(title_: str, rows: Sequence[Mapping] | None):
        ws = wb.create_sheet(title_)
        n = len(rows) if rows else DATA_ROWS
        for j, name in enumerate(headers, 1):
            info = cols[name]
            c = ws.cell(1, j, name)
            c.font = white
            c.fill = PatternFill("solid", fgColor=_REQUIRED_FILL if info["required"] else _OPTIONAL_FILL)
            text = f"{_describe(info)}{' - required' if info['required'] else ''}"
            if info.get("lookup"):
                text += f"\ncodes: {info['lookup']}"
            if notes.get(name):
                text += f"\n{notes[name]}"
            c.comment = Comment(text, "MineGeo")
            letter = get_column_letter(j)
            ws.column_dimensions[letter].width = max(12, len(name) + 3)
            fmt = "dd/mm/yyyy" if info["type"] in DATE_TYPES else ("@" if info["type"] in ("nvarchar", "varchar",
                                                                                           "nchar", "char") else None)
            if fmt:
                for i in range(2, n + 2):
                    ws.cell(i, j).number_format = fmt
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}1"
        for i, rec in enumerate(rows or [], 2):
            for j, name in enumerate(headers, 1):
                if rec.get(name) is not None:
                    ws.cell(i, j, rec[name])
        return ws

    data = sheet("Data", None)
    last = DATA_ROWS + 1
    for j, name in enumerate(headers, 1):
        info = cols[name]
        letter = get_column_letter(j)
        key = info.get("lookup")
        t = info["type"]
        dv = None
        if key and key in list_ref:
            dv = DataValidation(type="list", formula1=f"={list_ref[key]}")
            dv.error = f"Pick a code from {key}"
        elif t == "bit":
            dv = DataValidation(type="list", formula1='"0,1"')
            dv.error = "0 or 1"
        elif t in DATE_TYPES:
            dv = DataValidation(type="date", operator="greaterThan", formula1="DATE(1990,1,1)")
            dv.error = "Enter a date (dd/mm/yyyy)"
        elif t in NUMERIC_TYPES:
            dv = DataValidation(type="whole" if t in _WHOLE else "decimal", operator="between",
                                formula1="-1000000000000", formula2="1000000000000")
            dv.error = f"{name} must be a {'whole ' if t in _WHOLE else ''}number"
        elif info.get("max_length"):
            dv = DataValidation(type="textLength", operator="lessThanOrEqual", formula1=str(info["max_length"]))
            dv.error = f"{name} holds at most {info['max_length']} characters"
        if dv is not None:
            dv.errorTitle = "Import check"
            dv.showErrorMessage = True
            dv.allow_blank = True
            data.add_data_validation(dv)
            dv.add(f"{letter}2:{letter}{last}")

    if example_rows:
        ex = sheet("Example", example_rows)
        ex.sheet_properties.tabColor = "BA7517"
        ex.cell(len(example_rows) + 3, 1, "EXAMPLE ONLY - do not import these rows").font = Font(bold=True,
                                                                                                color="A32D2D")
    wb.move_sheet("Lists", offset=len(wb.sheetnames))
    wb.active = wb.sheetnames.index("Data")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path
