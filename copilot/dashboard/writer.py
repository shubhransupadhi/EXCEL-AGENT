"""Write the analysis into an .xlsx file.

By default this is NON-DESTRUCTIVE: it writes to a separate results file and
never touches the company's original spreadsheet. Pass inplace=True to add an
'AI_Analysis' sheet into the original workbook instead.
"""

from __future__ import annotations

import os
from typing import Any, Dict, List

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

SHEET_NAME = "AI_Analysis"

_TITLE_FONT = Font(size=14, bold=True, color="1F3864")
_LABEL_FONT = Font(bold=True, color="44546A")
_HEADER_FONT = Font(bold=True, color="FFFFFF")
_HEADER_FILL = PatternFill("solid", fgColor="4472C4")
_WRAP = Alignment(wrap_text=True, vertical="top")
_THIN = Side(style="thin", color="D9D9D9")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)


def write_report(
    path: str,
    question: str,
    plan: Dict[str, Any],
    narrative: str,
    table_title: str,
    table: List[List[Any]],
    trace: List[str],
    engine: str,
    inplace: bool = False,
    output: str | None = None,
) -> str:
    """Render the report and return the path it was written to."""
    if inplace:
        wb = openpyxl.load_workbook(path)
        if SHEET_NAME in wb.sheetnames:
            del wb[SHEET_NAME]
        ws = wb.create_sheet(SHEET_NAME, 0)
        out_path = path
    else:
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = SHEET_NAME
        out_path = output or _default_output(path)

    _render(ws, question, narrative, table_title, table, trace, engine)
    wb.save(out_path)
    return out_path


def _default_output(path: str) -> str:
    base, _ = os.path.splitext(path)
    return base + "_AI_Analysis.xlsx"


def _render(ws, question, narrative, table_title, table, trace, engine) -> None:
    row = 1

    ws.cell(row=row, column=1, value="AI Spreadsheet Copilot").font = _TITLE_FONT
    row += 2

    row = _kv(ws, row, "Question", question)
    row = _kv(ws, row, "Planner", "Internal GPT model" if engine == "gpt" else "Offline (built-in) planner")
    row += 1

    ws.cell(row=row, column=1, value="Analysis").font = _LABEL_FONT
    row += 1
    cell = ws.cell(row=row, column=1, value=narrative)
    cell.alignment = _WRAP
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=6)
    ws.row_dimensions[row].height = max(30, 15 * (1 + len(narrative) // 90))
    row += 2

    ws.cell(row=row, column=1, value=table_title).font = _LABEL_FONT
    row += 1
    table_start = row
    row = _write_table(ws, row, table)
    _add_chart(ws, table, table_start, row + 1, table_title)
    row += 1

    ws.cell(row=row, column=1, value="Execution steps").font = _LABEL_FONT
    row += 1
    for line in trace:
        ws.cell(row=row, column=1, value="• " + line)
        row += 1

    _autosize(ws, table)


def _add_chart(ws, table, header_row: int, anchor_row: int, title: str) -> None:
    """Add a bar chart when the table is a label column + numeric column(s)."""
    from openpyxl.chart import BarChart, Reference

    if len(table) < 3 or len(table[0]) < 2:
        return  # need a header + 2+ data rows and at least 2 columns
    n_rows = len(table)
    n_cols = len(table[0])
    # Require the second column to be numeric in the data rows.
    if not all(isinstance(r[1], (int, float)) for r in table[1:]):
        return
    last_data_row = header_row + n_rows - 1
    try:
        chart = BarChart()
        chart.type = "col"
        chart.title = title
        chart.height = 8
        chart.width = 16
        data = Reference(ws, min_col=2, max_col=min(n_cols, 5),
                         min_row=header_row, max_row=last_data_row)
        cats = Reference(ws, min_col=1, min_row=header_row + 1, max_row=last_data_row)
        chart.add_data(data, titles_from_data=True)
        chart.set_categories(cats)
        chart.legend = None if n_cols == 2 else chart.legend
        ws.add_chart(chart, f"A{anchor_row}")
    except Exception:  # noqa: BLE001 - a chart is a nice-to-have, never fatal
        pass


def _kv(ws, row: int, label: str, value: Any) -> int:
    ws.cell(row=row, column=1, value=label).font = _LABEL_FONT
    ws.cell(row=row, column=2, value=str(value))
    return row + 1


def _write_table(ws, start_row: int, table: List[List[Any]]) -> int:
    if not table:
        return start_row
    for r_off, row_vals in enumerate(table):
        for c_off, val in enumerate(row_vals):
            cell = ws.cell(row=start_row + r_off, column=1 + c_off, value=val)
            cell.border = _BORDER
            if r_off == 0:
                cell.font = _HEADER_FONT
                cell.fill = _HEADER_FILL
    return start_row + len(table)


def _autosize(ws, table: List[List[Any]]) -> None:
    if not table:
        return
    widths: Dict[int, int] = {}
    for row_vals in table:
        for c_off, val in enumerate(row_vals):
            widths[c_off] = max(widths.get(c_off, 10), min(60, len(str(val)) + 2))
    for c_off, width in widths.items():
        ws.column_dimensions[get_column_letter(1 + c_off)].width = width
