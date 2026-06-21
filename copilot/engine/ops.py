"""The execution operations -- the generic spreadsheet engine.

Every operation is Frame -> Frame, so they compose freely. The engine does
ALL computation; the AI only decides which operations to run. Nothing here
knows anything about a specific domain or column name.

Supported actions: search, filter, group (with metrics incl. ratio),
distinct, sort, limit, compare, statistics, select, summary.
"""

from __future__ import annotations

import statistics as _stats
from typing import Any, Dict, List, Optional

from ..spreadsheet.schema import to_number
from .frame import Frame

Cond = Dict[str, Any]


def _s(v: Any) -> str:
    return str(v).strip()


def _lower(v: Any) -> str:
    return _s(v).lower()


def _cond(cell: Any, op: str, val: Any) -> bool:
    """Evaluate one condition. Shared by filter and the ratio metric."""
    op = (op or "eq").lower()
    if op in ("gt", "gte", "lt", "lte"):
        a, b = to_number(cell), to_number(val)
        if a is None or b is None:
            return False
        return {"gt": a > b, "gte": a >= b, "lt": a < b, "lte": a <= b}[op]
    if op == "contains":
        return _lower(val) in _lower(cell)
    if op == "neq":
        return _lower(cell) != _lower(val)
    if op == "in":
        vals = val if isinstance(val, list) else [val]
        return _lower(cell) in [_lower(x) for x in vals]
    return _lower(cell) == _lower(val)


# --------------------------------------------------------------------------
# Row-level operations
# --------------------------------------------------------------------------

def op_search(frame: Frame, value: Any, columns: Optional[List[str]] = None) -> Frame:
    needle = _lower(value)
    if not needle:
        return frame
    out = []
    for r in frame.rows:
        cols = columns if columns else frame.columns
        for c in cols:
            if needle in _lower(r.get(c, "")):
                out.append(r)
                break
    return Frame(frame.columns, out, kind="rows", meta={"search": value})


def op_filter(frame: Frame, conditions: List[Cond], logic: str = "and") -> Frame:
    """Filter rows. Conditions reference WHATEVER columns the frame has now,
    so after a group this doubles as a HAVING clause (e.g. approval_rate>80)."""
    if not conditions:
        return frame
    use_and = (logic or "and").lower() != "or"
    out = []
    for r in frame.rows:
        results = [
            _cond(r.get(c.get("column"), ""), c.get("op", "eq"), c.get("value"))
            for c in conditions
        ]
        if (all(results) if use_and else any(results)):
            out.append(r)
    return Frame(frame.columns, out, kind=frame.kind, meta=dict(frame.meta))


def op_sort(frame: Frame, by: str, order: str = "desc") -> Frame:
    reverse = (order or "desc").lower() != "asc"

    def key(r: Dict[str, Any]):
        n = to_number(r.get(by, ""))
        return (0, n) if n is not None else (1, _lower(r.get(by, "")))

    return Frame(
        frame.columns, sorted(frame.rows, key=key, reverse=reverse),
        kind=frame.kind, meta=dict(frame.meta),
    )


def op_limit(frame: Frame, n: Any) -> Frame:
    try:
        n = int(n)
    except (TypeError, ValueError):
        return frame
    rows = frame.rows[:n] if n >= 0 else frame.rows
    return Frame(frame.columns, rows, kind=frame.kind, meta=dict(frame.meta))


def op_select(frame: Frame, columns: List[str], distinct: bool = False) -> Frame:
    cols = [c for c in columns if c]
    if not cols:
        return frame
    out, seen = [], set()
    for r in frame.rows:
        nr = {c: r.get(c, "") for c in cols}
        if distinct:
            key = tuple(nr[c] for c in cols)
            if key in seen:
                continue
            seen.add(key)
        out.append(nr)
    return Frame(cols, out, kind="rows", meta={})


# --------------------------------------------------------------------------
# Metrics (used by group and compare)
# --------------------------------------------------------------------------

def _metric_name(m: Dict[str, Any]) -> str:
    if m.get("name"):
        return m["name"]
    t = (m.get("type") or "count").lower()
    if t == "count":
        return "count"
    if t == "ratio":
        target = m.get("equals", m.get("value", ""))
        return (f"{target}_rate".strip("_")) or "ratio"
    col = m.get("column", "")
    return f"{t}({col})" if col else t


def _normalize_metrics(metrics: Any) -> List[Dict[str, Any]]:
    if metrics is None:
        return [{"type": "count"}]
    if isinstance(metrics, dict):
        return [metrics]
    if isinstance(metrics, list) and metrics:
        return metrics
    return [{"type": "count"}]


def _compute_metric(group_rows: List[Dict[str, Any]], m: Dict[str, Any]) -> Any:
    mtype = (m.get("type") or "count").lower()
    if mtype == "count":
        return len(group_rows)
    if mtype == "ratio":
        # Percentage of rows in the group matching a condition, e.g. the
        # share where Status == "Approved" -> an "approval rate".
        col = m.get("column")
        op = m.get("op", "eq")
        target = m.get("equals", m.get("value"))
        denom = len(group_rows)
        if denom == 0:
            return 0
        num = sum(1 for r in group_rows if _cond(r.get(col, ""), op, target))
        return round(100.0 * num / denom, 2)
    col = m.get("column")
    nums = [to_number(r.get(col, "")) for r in group_rows]
    nums = [x for x in nums if x is not None]
    if not nums:
        return 0
    if mtype == "sum":
        return round(sum(nums), 4)
    if mtype in ("avg", "average", "mean"):
        return round(sum(nums) / len(nums), 4)
    if mtype == "min":
        return min(nums)
    if mtype == "max":
        return max(nums)
    if mtype == "median":
        return _stats.median(nums)
    return len(group_rows)


# --------------------------------------------------------------------------
# Aggregating operations (collapse rows -> a derived table)
# --------------------------------------------------------------------------

def op_group(
    frame: Frame,
    by: str,
    metrics: Any = None,
    limit: Optional[int] = None,
    sort_default: bool = True,
) -> Frame:
    metrics = _normalize_metrics(metrics)
    names = [_metric_name(m) for m in metrics]

    groups: Dict[str, List[Dict[str, Any]]] = {}
    order: List[str] = []
    for r in frame.rows:
        key = _s(r.get(by, ""))
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(r)

    out = []
    for key in order:
        row = {by: key}
        for m, name in zip(metrics, names):
            row[name] = _compute_metric(groups[key], m)
        out.append(row)

    result = Frame(
        [by] + names, out, kind="group",
        meta={"group_by": by, "metric_names": names, "total_groups": len(out)},
    )
    if sort_default and names:
        result = op_sort(result, names[0], "desc")
    if limit:
        result = op_limit(result, limit)
    return result


def op_distinct(frame: Frame, column: str, limit: Optional[int] = None) -> Frame:
    counts: Dict[str, int] = {}
    order: List[str] = []
    for r in frame.rows:
        v = _s(r.get(column, ""))
        if v == "":
            continue
        if v not in counts:
            counts[v] = 0
            order.append(v)
        counts[v] += 1
    rows = [{column: v, "count": counts[v]} for v in order]
    rows.sort(key=lambda x: -x["count"])
    unique = len(rows)
    if limit:
        rows = rows[: int(limit)]
    return Frame(
        [column, "count"], rows, kind="distinct",
        meta={"column": column, "unique_count": unique},
    )


def op_compare(
    frame: Frame, group_by: str, split_by: str, metric: Optional[Dict[str, Any]] = None
) -> Frame:
    metric = metric or {"type": "count"}
    splits: List[str] = []
    table: Dict[str, Dict[str, List[Dict[str, Any]]]] = {}
    order: List[str] = []
    for r in frame.rows:
        g, s = _s(r.get(group_by, "")), _s(r.get(split_by, ""))
        if g not in table:
            table[g] = {}
            order.append(g)
        if s not in splits:
            splits.append(s)
        table[g].setdefault(s, []).append(r)

    rows = []
    for g in order:
        row = {group_by: g}
        for s in splits:
            row[s] = _compute_metric(table[g].get(s, []), metric)
        rows.append(row)
    return Frame(
        [group_by] + splits, rows, kind="compare",
        meta={"group_by": group_by, "split_by": split_by, "splits": splits},
    )


def op_statistics(frame: Frame, column: str) -> Frame:
    nums = [to_number(r.get(column, "")) for r in frame.rows]
    nums = [x for x in nums if x is not None]
    if not nums:
        return Frame(["Statistic", "Value"], [], kind="statistics",
                     meta={"column": column, "empty": True})
    stats = {
        "count": len(nums),
        "sum": round(sum(nums), 4),
        "min": min(nums),
        "max": max(nums),
        "mean": round(sum(nums) / len(nums), 4),
        "median": _stats.median(nums),
    }
    if len(nums) > 1:
        stats["stdev"] = round(_stats.pstdev(nums), 4)
    rows = [{"Statistic": k, "Value": v} for k, v in stats.items()]
    return Frame(["Statistic", "Value"], rows, kind="statistics", meta={"column": column})


def op_summary(schema: Dict[str, Any]) -> Frame:
    rows = []
    for c in schema.get("columns", []):
        if c.get("type") == "number":
            detail = f"min {c.get('min')}, max {c.get('max')}, mean {c.get('mean')}"
        else:
            detail = f"{c.get('distinct_estimate', '?')} unique"
        rows.append({
            "Column": c["name"],
            "Type": c.get("type", ""),
            "Detail": detail,
            "Examples": ", ".join(str(x) for x in c.get("examples", [])[:4]),
        })
    return Frame(["Column", "Type", "Detail", "Examples"], rows, kind="summary",
                 meta={"row_count": schema.get("row_count")})
