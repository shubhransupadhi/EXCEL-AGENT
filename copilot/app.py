"""Master controller -- the orchestrator (formerly `ask_ai`).

    Spreadsheet
      -> build_records        (parser)
      -> discover_schema      (schema)
      -> plan                 (planner: GPT or offline)
      -> execute_pipeline     (engine)
      -> narrate              (summarizer)
      -> write_report         (dashboard)
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from .config import Config
from .dashboard.report import build_table
from .dashboard.writer import write_report
from .engine.pipeline import execute_pipeline
from .llm.client import LLMClient
from .llm.planner import Planner
from .llm.summarizer import narrate
from .spreadsheet.parser import build_records
from .spreadsheet.schema import discover_schema


def run(
    path: str,
    question: str,
    sheet: Optional[str] = None,
    inplace: bool = False,
    output: Optional[str] = None,
    config: Optional[Config] = None,
) -> Dict[str, Any]:
    config = config or Config.from_env()
    llm = LLMClient(config)

    headers, records = build_records(path, sheet)
    schema = discover_schema(headers, records)

    plan = Planner(llm).plan(question, schema)
    exec_result = execute_pipeline(records, plan, schema=schema, headers=headers)
    frame = exec_result["frame"]

    narrative = narrate(llm, question, plan, frame, schema)
    title, table = build_table(frame, plan.get("intent", ""))

    engine = plan.get("_engine", "offline")
    out_path = write_report(
        path,
        question=question,
        plan=plan,
        narrative=narrative,
        table_title=title,
        table=table,
        trace=exec_result["trace"],
        engine=engine,
        inplace=inplace,
        output=output,
    )

    return {
        "plan": plan,
        "engine": engine,
        "frame": frame,
        "narrative": narrative,
        "table": table,
        "table_title": title,
        "trace": exec_result["trace"],
        "out_path": out_path,
        "row_count": schema["row_count"],
    }


def format_console(result: Dict[str, Any]) -> str:
    """A readable summary for the terminal."""
    lines = []
    lines.append("=" * 60)
    engine = "Internal GPT model" if result["engine"] == "gpt" else "Offline planner (no model configured)"
    lines.append(f"Planner : {engine}")
    lines.append(f"Rows    : {result['row_count']} in sheet")
    lines.append(f"Intent  : {result['plan'].get('intent', '(none)')}")
    lines.append("-" * 60)
    lines.append("Analysis:")
    lines.append(result["narrative"])
    lines.append("-" * 60)
    lines.append(result["table_title"] + ":")
    for r_off, row in enumerate(result["table"][:15]):
        lines.append("  " + " | ".join(str(c) for c in row))
        if r_off == 0:
            lines.append("  " + "-" * 40)
    if len(result["table"]) > 15:
        lines.append(f"  ... ({len(result['table']) - 1} rows total)")
    lines.append("-" * 60)
    lines.append(f"Saved   : {result['out_path']}")
    lines.append("=" * 60)
    return "\n".join(lines)
