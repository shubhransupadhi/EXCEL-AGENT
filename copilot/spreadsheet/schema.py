"""Schema discovery.

The planner never sees the raw sheet -- it sees this compact profile: per
column, the type, real example values sampled from the WHOLE sheet, the
unique count, and the most frequent values. Whole-sheet sampling is what
lets the planner know a value like "TalentBeat_1939" lives in "Merchant
Name" even if it only appears on row 80,000.
"""

from __future__ import annotations

from collections import Counter
from typing import Any, Dict, List, Optional

LLM_EXAMPLES = 8
LOCAL_VALUES = 80


def to_number(value: Any) -> Optional[float]:
    """Best-effort numeric coercion; None when not a number."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        s = value.strip().replace(",", "")
        for sym in ("$", "€", "£", "₹", "%"):
            s = s.replace(sym, "")
        s = s.strip()
        if s == "":
            return None
        try:
            return float(s)
        except ValueError:
            return None
    return None


def discover_schema(
    headers: List[str], records: List[Dict[str, Any]]
) -> Dict[str, Any]:
    columns: List[Dict[str, Any]] = []

    for header in headers:
        values = [r.get(header, "") for r in records]
        non_empty = [v for v in values if str(v).strip() != ""]

        numeric_vals = [to_number(v) for v in non_empty]
        numeric_vals = [x for x in numeric_vals if x is not None]
        is_numeric = bool(non_empty) and len(numeric_vals) >= 0.8 * len(non_empty)

        col: Dict[str, Any] = {"name": header, "non_empty": len(non_empty)}

        if is_numeric and numeric_vals:
            col["type"] = "number"
            col["min"] = min(numeric_vals)
            col["max"] = max(numeric_vals)
            col["mean"] = round(sum(numeric_vals) / len(numeric_vals), 4)
            col["examples"] = [_fmt(x) for x in numeric_vals[:LLM_EXAMPLES]]
        else:
            col["type"] = "text"
            counter = Counter(str(v) for v in non_empty)
            col["distinct_estimate"] = len(counter)
            most_common = counter.most_common()
            col["top_values"] = [v for v, _ in most_common[:5]]
            # Examples shown to the LLM: a spread of distinct values.
            col["examples"] = [v for v, _ in most_common[:LLM_EXAMPLES]]
            # Broader local list (not sent to the LLM) for offline matching.
            col["values"] = [v for v, _ in most_common[:LOCAL_VALUES]]

        columns.append(col)

    return {"row_count": len(records), "columns": columns}


def compact_for_llm(schema: Dict[str, Any]) -> Dict[str, Any]:
    """Strip local-only fields so the GPT payload stays small."""
    out = {"row_count": schema.get("row_count", 0), "columns": []}
    for c in schema.get("columns", []):
        out["columns"].append({k: v for k, v in c.items() if k != "values"})
    return out


def _fmt(x: float) -> Any:
    return int(x) if float(x).is_integer() else round(x, 4)
