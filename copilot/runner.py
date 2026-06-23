"""The one shared entry point for every in-app integration.

`analyse(raw_rows, question)` takes a raw grid of cells (a list of rows, exactly
what a spreadsheet's "used range" gives you) plus a natural-language question,
and returns the answer. It imports NOTHING host-specific -- no openpyxl, no
xlwings, no LibreOffice UNO -- so it loads inside any Python:

  * the standalone CLI (`copilot/app.py` has its own copy of this flow that also
    writes an .xlsx report);
  * the Excel button (`excel_copilot.py`, via xlwings);
  * the LibreOffice button (`libreoffice_copilot.py`, via UNO).

Each front-end reads the open sheet its own way, calls analyse(), then writes
the result back its own way. The brain is identical everywhere.
"""

from __future__ import annotations

from typing import Any, Dict, List

from .config import Config
from .dashboard.report import build_table
from .engine.pipeline import execute_pipeline
from .llm.client import LLMClient
from .llm.planner import Planner
from .llm.summarizer import narrate
from .spreadsheet.parser import records_from_rows
from .spreadsheet.schema import discover_schema


def analyse(raw_rows: List[List[Any]], question: str) -> Dict[str, Any]:
    """Raw grid + question -> {narrative, title, table, trace, engine, row_count}."""
    headers, records = records_from_rows(raw_rows or [])
    if not headers:
        raise ValueError("No data found on this sheet.")

    config = Config.from_env()
    llm = LLMClient(config)
    schema = discover_schema(headers, records)

    plan = Planner(llm).plan(question, schema)
    exec_result = execute_pipeline(records, plan, schema=schema, headers=headers)
    frame = exec_result["frame"]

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
