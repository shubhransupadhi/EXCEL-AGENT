"""Frame -> business-friendly narrative.

The engine produces a small, exact result Frame. The summarizer explains it.
With the internal GPT model it writes fluent prose from the result ONLY
(never the raw sheet); offline it uses a deterministic template.
"""

from __future__ import annotations

import json
from typing import Any, Dict

from ..engine.frame import Frame
from .client import LLMClient, LLMUnavailable

SUMMARY_SYSTEM = """You are a data analyst. You receive a user's question, the
plan that was run, and the COMPUTED RESULT (already calculated by an engine, as
a small table). Explain what the result shows in clear, business-friendly
language. Use ONLY the numbers in the result -- never invent figures. 3-6
sentences."""


def narrate(
    llm: LLMClient,
    question: str,
    plan: Dict[str, Any],
    frame: Frame,
    schema: Dict[str, Any],
) -> str:
    if llm.available():
        try:
            payload = json.dumps(
                {
                    "question": question,
                    "plan": {k: v for k, v in plan.items() if not k.startswith("_")},
                    "result_columns": frame.columns,
                    "result_rows": frame.rows[:50],
                    "result_total_rows": len(frame),
                    "sheet_total_rows": schema.get("row_count"),
                },
                default=str,
            )
            return llm.chat(SUMMARY_SYSTEM, payload).strip()
        except LLMUnavailable:
            pass
    return template_summary(question, plan, frame, schema)


def template_summary(
    question: str, plan: Dict[str, Any], frame: Frame, schema: Dict[str, Any]
) -> str:
    k, m = frame.kind, frame.meta

    if k == "summary":
        cols = schema.get("columns", [])
        numeric = [c["name"] for c in cols if c.get("type") == "number"]
        text = [c["name"] for c in cols if c.get("type") == "text"]
        return (
            f"This sheet has {schema.get('row_count', 0)} row(s) and {len(cols)} "
            f"column(s). Text columns: {', '.join(text) or 'none'}. "
            f"Numeric columns: {', '.join(numeric) or 'none'}."
        )

    if k == "group":
        if not frame.rows:
            return "No groups were produced."
        gb = m.get("group_by")
        names = m.get("metric_names", [])
        top = frame.rows[0]
        lead_metric = names[0] if names else "value"
        return (
            f"Grouped by '{gb}'. '{top.get(gb)}' leads with "
            f"{_fmt(top.get(lead_metric))} ({lead_metric}), across "
            f"{m.get('total_groups', len(frame))} group(s)."
        )

    if k == "distinct":
        col, n = m.get("column"), m.get("unique_count")
        top = frame.rows[:3]
        lead = ", ".join(f"{r.get(col)} ({r.get('count')})" for r in top)
        extra = f" Most frequent: {lead}." if top else ""
        return f"Column '{col}' has {n} distinct value(s).{extra}"

    if k == "statistics":
        if m.get("empty"):
            return f"Column '{m.get('column')}' has no numeric values to analyse."
        s = {r["Statistic"]: r["Value"] for r in frame.rows}
        return (
            f"For '{m.get('column')}': count {_fmt(s.get('count'))}, "
            f"min {_fmt(s.get('min'))}, max {_fmt(s.get('max'))}, "
            f"average {_fmt(s.get('mean'))}, median {_fmt(s.get('median'))}."
        )

    if k == "compare":
        return (
            f"Comparison of '{m.get('group_by')}' across '{m.get('split_by')}' "
            f"values: {', '.join(m.get('splits', []))}. See the table for the "
            "full breakdown."
        )

    # kind == "rows"
    n = len(frame)
    if n == 0:
        return "No rows matched your request."
    return f"Found {n} matching row(s). The full set is in the table below."


def _fmt(x: Any) -> str:
    if isinstance(x, float):
        return f"{int(x):,}" if x.is_integer() else f"{x:,.2f}"
    if isinstance(x, int):
        return f"{x:,}"
    return str(x)
