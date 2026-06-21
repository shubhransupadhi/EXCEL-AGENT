"""Frame -> a flat table (list of rows) for display and writing.

Generic: it renders whatever columns the final Frame has, regardless of the
question. Returns (title, table) where table[0] is the header row.
"""

from __future__ import annotations

from typing import Any, List, Tuple

from ..engine.frame import Frame

MAX_ROWS = 500


def build_table(frame: Frame, intent: str = "") -> Tuple[str, List[List[Any]]]:
    table: List[List[Any]] = [list(frame.columns)]
    for r in frame.rows[:MAX_ROWS]:
        table.append([_round(r.get(c, "")) for c in frame.columns])
    return _title(frame, intent), table


def _title(frame: Frame, intent: str) -> str:
    k, m = frame.kind, frame.meta
    if k == "group":
        return f"Grouped by {m.get('group_by')} ({m.get('total_groups', len(frame))} groups)"
    if k == "distinct":
        return f"Distinct values of {m.get('column')} ({m.get('unique_count')} unique)"
    if k == "statistics":
        return f"Statistics for {m.get('column')}"
    if k == "compare":
        return f"{m.get('group_by')} compared across {m.get('split_by')}"
    if k == "summary":
        return f"Spreadsheet summary ({m.get('row_count')} rows)"
    return f"Matching rows ({len(frame)} found)"


def _round(v: Any) -> Any:
    if isinstance(v, float):
        return round(v, 4)
    return v
