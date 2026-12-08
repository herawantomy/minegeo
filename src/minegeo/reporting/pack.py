"""Report pack: one Excel workbook that gathers the results of a period, with a summary sheet and charts.

Give it any of the tables MineGeo writes - reconciliation factors, class or mined summaries, the stockpile ledger,
the metallurgical balance, composites or block models - and it recognises each by its columns:

- reconciliation factors -> factor table + chart of tonnage, grade and metal factors per period
- class / mined summary  -> tonnes, grade and metal per class + tonnes chart
- stockpile ledger       -> movements + balance chart per stockpile
- metallurgical balance  -> recoveries + recovery chart
- anything else          -> copied as a sheet

The summary sheet lists the period, when and with which MineGeo version the pack was made, every section with its
headline numbers, and the notes and sign-off line (decision A5: name, date, comment).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping
from pathlib import Path

import pandas as pd

from minegeo import __version__

KIND_COLUMNS = {
    "recon": {"factor", "tonnage_factor", "grade_factor", "metal_factor"},
    "classes": {"class", "tonnes"},
    "ledger": {"stockpile_id", "movement", "balance_t"},
    "met_balance": {"element", "stream", "recovery_pct"},
}


def kind_of(df: pd.DataFrame) -> str:
    """Which known MineGeo table ``df`` is (``recon``, ``classes``, ``ledger``, ``met_balance`` or ``table``)."""
    cols = set(df.columns)
    for kind, need in KIND_COLUMNS.items():
        if need <= cols:
            return kind
    return "table"


def _headline(kind: str, df: pd.DataFrame) -> str:
    if df.empty:
        return "no rows"
    if kind == "recon":
        ok = df[df["status"] == "ok"] if "status" in df.columns else df
        parts = []
        for f, g in ok.groupby("factor"):
            parts.append(f"{f} metal {g['metal_factor'].min():.2f}-{g['metal_factor'].max():.2f}")
        return "; ".join(parts) or "no factor available"
    if kind == "classes":
        return "; ".join(f"{r['class']} {r['tonnes']:,.0f} t" for _, r in df.iterrows())
    if kind == "ledger":
        last = df.groupby("stockpile_id").tail(1)
        return "; ".join(f"{r['stockpile_id']} {r['balance_t']:,.0f} t" for _, r in last.iterrows())
    if kind == "met_balance":
        prod = df[~df["stream"].isin(["Feed", "Tailings", "balance"])]
        return "; ".join(f"{e} {g['recovery_pct'].sum():.1f} %" for e, g in prod.groupby("element")) or "no products"
    return f"{len(df)} rows"


def report_pack(path: str | Path, tables: Mapping[str, pd.DataFrame], *, title: str = "Mine geology report",
                period: str = "", notes: str = "", prepared_by: str = "") -> Path:
    """Write the report pack.

    Args:
        path: ``.xlsx`` file to write.
        tables: ``{section name: table}``; each table is recognised by its columns.
        title, period: shown on the summary sheet.
        notes: free text for the summary sheet.
        prepared_by: name for the sign-off line (empty = to be signed).

    Returns:
        The path written.
    """
    from openpyxl import Workbook
    from openpyxl.chart import BarChart, LineChart, Reference
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    bold, head = Font(bold=True), Font(bold=True, color="FFFFFF")
    fill = PatternFill("solid", fgColor="0F6E56")
    ws["A1"] = title
    ws["A1"].font = Font(bold=True, size=16)
    meta = [("Period", period or "-"), ("Made", dt.datetime.now().strftime("%d/%m/%Y %H:%M")),
            ("MineGeo", __version__)]
    r = 3
    for k, v in meta:
        ws.cell(r, 1, k).font = bold
        ws.cell(r, 2, v)
        r += 1
    r += 1
    for j, h in enumerate(["Section", "Kind", "Headline"], 1):
        c = ws.cell(r, j, h)
        c.font, c.fill = head, fill
    used = set()
    for name, df in tables.items():
        kind = kind_of(df)
        sheet = "".join(ch for ch in name if ch not in '[]:*?/\\')[:28] or "Table"
        base, n = sheet, 2
        while sheet in used:
            sheet, n = f"{base[:25]}_{n}", n + 1
        used.add(sheet)
        r += 1
        ws.cell(r, 1, name)
        ws.cell(r, 2, kind)
        ws.cell(r, 3, _headline(kind, df)).alignment = Alignment(wrap_text=True)

        sh = wb.create_sheet(sheet)
        cols = list(df.columns)
        for j, c in enumerate(cols, 1):
            cell = sh.cell(1, j, str(c))
            cell.font, cell.fill = head, fill
            sh.column_dimensions[get_column_letter(j)].width = max(10, min(28, len(str(c)) + 3))
        for i, row in enumerate(df.itertuples(index=False), 2):
            for j, v in enumerate(row, 1):
                if isinstance(v, float) and pd.isna(v):
                    continue
                sh.cell(i, j, v.item() if hasattr(v, "item") else v)
        sh.freeze_panes = "A2"
        nrow = len(df) + 1
        if nrow < 2:
            continue
        if kind == "recon":
            chart = BarChart()
            chart.title, chart.y_axis.title = "Reconciliation factors", "factor"
            for col in ("tonnage_factor", "grade_factor", "metal_factor"):
                j = cols.index(col) + 1
                chart.add_data(Reference(sh, min_col=j, min_row=1, max_row=nrow), titles_from_data=True)
            labels = sh.cell(1, len(cols) + 1, "label")
            for i, (p_, f_) in enumerate(zip(df["period"].astype(str), df["factor"].astype(str)), 2):
                sh.cell(i, len(cols) + 1, f"{p_} {f_}")
            chart.set_categories(Reference(sh, min_col=len(cols) + 1, min_row=2, max_row=nrow))
            chart.width, chart.height = 24, 9
            sh.add_chart(chart, f"{get_column_letter(len(cols) + 3)}2")
            labels.font = bold
        elif kind == "classes":
            chart = BarChart()
            chart.title, chart.y_axis.title = "Tonnes per class", "t"
            chart.add_data(Reference(sh, min_col=cols.index("tonnes") + 1, min_row=1, max_row=nrow),
                           titles_from_data=True)
            chart.set_categories(Reference(sh, min_col=cols.index("class") + 1, min_row=2, max_row=nrow))
            sh.add_chart(chart, f"{get_column_letter(len(cols) + 2)}2")
        elif kind == "ledger":
            chart = LineChart()
            chart.title, chart.y_axis.title = "Stockpile balance", "t"
            chart.add_data(Reference(sh, min_col=cols.index("balance_t") + 1, min_row=1, max_row=nrow),
                           titles_from_data=True)
            if "date" in cols:
                chart.set_categories(Reference(sh, min_col=cols.index("date") + 1, min_row=2, max_row=nrow))
            chart.width = 24
            sh.add_chart(chart, f"{get_column_letter(len(cols) + 2)}2")
        elif kind == "met_balance":
            chart = BarChart()
            chart.title, chart.y_axis.title = "Recovery", "%"
            chart.add_data(Reference(sh, min_col=cols.index("recovery_pct") + 1, min_row=1, max_row=nrow),
                           titles_from_data=True)
            for i, (e, p_) in enumerate(zip(df["element"].astype(str), df["product"].astype(str)), 2):
                sh.cell(i, len(cols) + 1, f"{e} {p_}")
            chart.set_categories(Reference(sh, min_col=len(cols) + 1, min_row=2, max_row=nrow))
            chart.width = 24
            sh.add_chart(chart, f"{get_column_letter(len(cols) + 3)}2")
    r += 2
    ws.cell(r, 1, "Notes").font = bold
    ws.cell(r, 2, notes or "-").alignment = Alignment(wrap_text=True)
    r += 2
    ws.cell(r, 1, "Prepared by").font = bold
    ws.cell(r, 2, prepared_by or "____________________")
    ws.cell(r + 1, 1, "Approved by").font = bold
    ws.cell(r + 1, 2, "____________________   date ____________")
    for letter, width in zip("ABC", (22, 22, 90)):
        ws.column_dimensions[letter].width = width
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path
