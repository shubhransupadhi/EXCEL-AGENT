"""The execution pipeline.

Runs a plan's steps in order, threading a single Frame through them. Because
every step is Frame -> Frame, ANY sequence composes -- including chains that
keep transforming an already-aggregated table:

    filter (Card Type = EBC)
      -> group (Merchant, metric=approval_rate)
      -> filter (approval_rate > 80)        <- HAVING on a derived column
      -> sort (approval_rate desc)
      -> limit (5)

The step vocabulary is tolerant: it accepts both the rich form and simpler
synonyms so plans from the GPT planner and the offline planner both run.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from . import ops
from .frame import Frame


def execute_pipeline(
    source: Any,
    plan: Dict[str, Any],
    schema: Optional[Dict[str, Any]] = None,
    headers: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """`source` may be a Frame, or a list of record dicts (+ headers)."""
    if isinstance(source, Frame):
        frame = source
    else:
        frame = Frame.from_records(headers or [], source)

    trace: List[str] = []

    for step in plan.get("steps", []):
        action = (step.get("action") or "").lower()

        if action == "search":
            frame = ops.op_search(frame, step.get("value", ""), step.get("columns"))
            trace.append(f"search '{step.get('value', '')}' -> {len(frame)} rows")

        elif action in ("filter", "where", "having"):
            conds = step.get("conditions") or step.get("filters") or []
            frame = ops.op_filter(frame, conds, step.get("logic", "and"))
            trace.append(f"filter -> {len(frame)} rows")

        elif action in ("group", "aggregate", "groupby"):
            by = step.get("by") or step.get("group_by") or step.get("column")
            metrics = step.get("metrics")
            if not metrics:
                metrics = [step.get("metric") or {"type": "count"}]
            frame = ops.op_group(frame, by, metrics, step.get("limit"))
            trace.append(f"group by {by} -> {len(frame)} groups")

        elif action == "distinct":
            frame = ops.op_distinct(frame, step.get("column"), step.get("limit"))
            trace.append(f"distinct {step.get('column')} -> {len(frame)} values")

        elif action == "sort":
            by = step.get("by") or step.get("column")
            frame = ops.op_sort(frame, by, step.get("order", "desc"))
            trace.append(f"sort by {by} {step.get('order', 'desc')}")

        elif action in ("limit", "top", "top_n"):
            n = step.get("n", step.get("value", step.get("limit", 10)))
            frame = ops.op_limit(frame, n)
            trace.append(f"limit {n} -> {len(frame)} rows")

        elif action == "compare":
            frame = ops.op_compare(
                frame,
                step.get("group_by") or step.get("by"),
                step.get("split_by"),
                step.get("metric"),
            )
            trace.append(
                f"compare {step.get('group_by')} x {step.get('split_by')}"
            )

        elif action == "statistics":
            frame = ops.op_statistics(frame, step.get("column"))
            trace.append(f"statistics {step.get('column')}")

        elif action in ("select", "return_column", "project"):
            cols = step.get("columns") or [
                step.get("column") or step.get("return_column")
            ]
            frame = ops.op_select(
                frame, cols, step.get("distinct", action == "return_column")
            )
            trace.append(f"select {cols}")

        elif action in ("summary", "summarize"):
            frame = ops.op_summary(schema or {})
            trace.append("summary")

        else:
            trace.append(f"unknown action '{action}' (skipped)")

    return {"frame": frame, "trace": trace, "result_row_count": len(frame)}
