"""Run the AI Spreadsheet Copilot INSIDE an open Excel workbook (via xlwings).

This is an ADDITIONAL front door. The standalone tool (`main.py`, `agent.py`,
`agent_gui.py`) keeps working exactly as before -- this file only adds live
Excel integration and reuses the same engine, so nothing is duplicated.

Two ways to use it from Excel (Windows + Excel + the xlwings add-in):

  1) Ribbon button "Run main"
     - Type your question in cell  B1  of any sheet.
     - On the xlwings ribbon tab, click  Run main.
     - The answer is written into an  "AI_Analysis"  sheet in the SAME open
       workbook (with a chart), and a short note is dropped next to B1.

  2) Formula (spills the answer straight into the cells)
        =COPILOT("top 5 merchants")
        =COPILOT("average amount by region")

Both paths read whatever sheet/data you currently have open -- any columns,
any subject -- and never need the file saved first.
"""

from __future__ import annotations

import os
import sys
from typing import Any, List

# Make sure the local package is importable when Excel launches Python.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import xlwings as xw

from copilot.config import Config
from copilot.dashboard.report import build_table
from copilot.engine.frame import Frame
from copilot.engine.pipeline import execute_pipeline
from copilot.llm.client import LLMClient
from copilot.llm.planner import Planner
from copilot.llm.summarizer import narrate
from copilot.spreadsheet.parser import records_from_rows
from copilot.spreadsheet.schema import discover_schema

RESULT_SHEET = "AI_Analysis"
QUESTION_CELL = "B1"


# --------------------------------------------------------------------------
# Core: run the copilot against an already-open sheet's cells.
# --------------------------------------------------------------------------

def _analyse(raw_rows: List[List[Any]], question: str) -> dict:
    """Shared logic: raw grid + question -> answer (narrative, title, table)."""
    headers, records = records_from_rows(raw_rows or [])
    if not headers:
        raise ValueError("No data found on this sheet.")

    config = Config.from_env()
    llm = LLMClient(config)
    schema = discover_schema(headers, records)

    plan = Planner(llm).plan(question, schema)
    exec_result = execute_pipeline(records, plan, schema=schema, headers=headers)
    frame: Frame = exec_result["frame"]

    narrative = narrate(llm, question, plan, frame, schema)
    title, table = build_table(frame, plan.get("intent", ""))

    return {
        "narrative": narrative,
        "title": title,
        "table": table,
        "trace": exec_result["trace"],
        "engine": plan.get("_engine", "offline"),
        "row_count": schema["row_count"],
    }


def _used_grid(sheet) -> List[List[Any]]:
    """Read the sheet's used range as a list-of-rows, robust to 1x1 sheets."""
    value = sheet.used_range.value
    if value is None:
        return []
    if not isinstance(value, list):
        return [[value]]
    if value and not isinstance(value[0], list):
        return [value]  # a single row came back flat
    return value


# --------------------------------------------------------------------------
# Path 1: the ribbon "Run main" button.
# --------------------------------------------------------------------------

def main() -> None:
    """Entry point for the xlwings 'Run main' ribbon button.

    Reads the question from cell B1 of the active sheet, computes the answer,
    and writes it into the AI_Analysis sheet of the SAME workbook.
    """
    book = xw.Book.caller()
    src = book.sheets.active

    question = src.range(QUESTION_CELL).value
    if not question or not str(question).strip():
        src.range(QUESTION_CELL).value = "Type your question here, then click Run main"
        return

    question = str(question).strip()

    try:
        result = _analyse(_used_grid(src), question)
    except Exception as exc:  # noqa: BLE001 - report cleanly inside Excel
        src.range("C1").value = f"Copilot error: {exc}"
        return

    _write_result_sheet(book, question, result)
    src.range("C1").value = f"Done -> see the '{RESULT_SHEET}' sheet"


def _write_result_sheet(book, question: str, result: dict) -> None:
    if RESULT_SHEET in [s.name for s in book.sheets]:
        book.sheets[RESULT_SHEET].delete()
    ws = book.sheets.add(RESULT_SHEET, before=book.sheets[0])

    engine = "Internal GPT model" if result["engine"] == "gpt" else "Offline planner"
    ws.range("A1").value = "AI Spreadsheet Copilot"
    ws.range("A1").font.bold = True
    ws.range("A1").font.size = 14

    ws.range("A3").value = "Question"
    ws.range("B3").value = question
    ws.range("A4").value = "Planner"
    ws.range("B4").value = engine

    ws.range("A6").value = "Analysis"
    ws.range("A6").font.bold = True
    ws.range("A7").value = result["narrative"]

    title_row = 9
    ws.range(f"A{title_row}").value = result["title"]
    ws.range(f"A{title_row}").font.bold = True

    table = result["table"]
    start = title_row + 1
    if table:
        ws.range(f"A{start}").value = table  # 2D write fills the block
        ws.range(f"A{start}").resize(1, len(table[0])).font.bold = True
        _add_native_chart(ws, table, start)

    ws.autofit("c")


def _add_native_chart(ws, table: List[List[Any]], header_row: int) -> None:
    """Add a real Excel chart when the table is label + numeric column(s)."""
    if len(table) < 3 or len(table[0]) < 2:
        return
    if not all(isinstance(r[1], (int, float)) for r in table[1:]):
        return
    try:
        n_rows = len(table)
        last = header_row + n_rows - 1
        data_rng = ws.range((header_row, 1), (last, min(len(table[0]), 5)))
        chart = ws.charts.add(left=ws.range("H2").left, top=ws.range("H2").top,
                              width=360, height=220)
        chart.set_source_data(data_rng)
        chart.chart_type = "column_clustered"
    except Exception:  # noqa: BLE001 - chart is a nice-to-have, never fatal
        pass


# --------------------------------------------------------------------------
# Path 2: the =COPILOT("...") worksheet formula.
# --------------------------------------------------------------------------

@xw.func
@xw.ret(expand="table")
def COPILOT(question: str) -> List[List[Any]]:
    """Excel formula: =COPILOT("your question"). Answer spills into cells."""
    if not question or not str(question).strip():
        return [["Type a question, e.g. =COPILOT(\"top 5 by amount\")"]]
    try:
        sheet = xw.Book.caller().sheets.active
        result = _analyse(_used_grid(sheet), str(question).strip())
    except Exception as exc:  # noqa: BLE001
        return [[f"Copilot error: {exc}"]]
    table = result["table"]
    return table if table else [["No results."]]


if __name__ == "__main__":
    # Allow a quick offline smoke test without Excel:
    #   python excel_copilot.py sample.xlsx "top 5 transaction types"
    import openpyxl

    if len(sys.argv) >= 3:
        wb = openpyxl.load_workbook(sys.argv[1], data_only=True, read_only=True)
        rows = list(wb[wb.sheetnames[0]].iter_rows(values_only=True))
        wb.close()
        out = _analyse(rows, sys.argv[2])
        print(out["title"])
        for r in out["table"][:10]:
            print("  " + " | ".join(str(c) for c in r))
    else:
        print("Usage: python excel_copilot.py <file.xlsx> \"<question>\"")
