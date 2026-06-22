"""The query planner.

Turns a natural-language question into a multi-step execution plan. Two
interchangeable brains:

  * GPT planner    - used when the internal model is configured. It can
                     decompose arbitrary questions into composable steps.
  * Offline planner - a rule-based fallback so the tool works with no model.
                      It is generic (matches the discovered schema, not any
                      hard-coded domain) and handles the common shapes,
                      including ratio / "approval rate" / filter+group+having.

The planner NEVER computes an answer -- it only emits a plan; the engine runs it.
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

from ..spreadsheet.schema import compact_for_llm, to_number
from .client import LLMClient, LLMUnavailable

PLANNER_SYSTEM = """You are a query planner for a generic spreadsheet assistant.
Convert the user's question into a JSON execution PLAN. You NEVER answer or
calculate -- you only choose composable steps and exact column names.

You are given the SCHEMA (column names, types, example values). Use EXACT
column names from it. Match values the user mentions to the column whose
examples contain them.

Return ONLY JSON: {"intent": "<short>", "steps": [ <step>, ... ]}

Steps run in order. Each step transforms the working table, so steps compose
freely (you can filter, then group, then filter the GROUPED result, etc.):

- {"action":"search","value":"<text>"}            rows where any cell contains text
- {"action":"filter","logic":"and|or","conditions":[{"column":"<c>","op":"eq|neq|contains|gt|gte|lt|lte","value":<v>}]}
- {"action":"group","by":"<c>","metrics":[{"name":"<label>","type":"count|sum|avg|min|max|median|ratio","column":"<c?>","equals":"<v?>"}]}
- {"action":"distinct","column":"<c>"}            unique values + counts
- {"action":"sort","by":"<c>","order":"asc|desc"} sorts the CURRENT table (raw or grouped)
- {"action":"limit","n":<int>}
- {"action":"compare","group_by":"<c>","split_by":"<c>","metric":{...}}
- {"action":"statistics","column":"<c>"}          min/max/mean/median
- {"action":"select","columns":["<c>"],"distinct":true|false}
- {"action":"summary"}

Metric notes:
- "ratio" = percentage of rows in each group matching a condition. For an
  approval rate, use type "ratio", column = the status column, equals =
  the approved value. Name it e.g. "approval_rate".
- After group, a `filter` on a metric name acts as HAVING (e.g. approval_rate > 80).

EXAMPLES
Q: Show all EBC transactions
{"intent":"filter EBC","steps":[{"action":"filter","conditions":[{"column":"Card Type","op":"eq","value":"EBC"}]}]}

Q: Find TalentBeat_1939
{"intent":"search","steps":[{"action":"search","value":"TalentBeat_1939"}]}

Q: List transaction types associated with TalentBeat_1939
{"intent":"types for merchant","steps":[{"action":"search","value":"TalentBeat_1939"},{"action":"distinct","column":"Transaction Type"}]}

Q: Top 10 transaction types by approved count
{"intent":"top types by approved","steps":[{"action":"filter","conditions":[{"column":"Status","op":"eq","value":"Approved"}]},{"action":"group","by":"Transaction Type","metrics":[{"name":"count","type":"count"}]},{"action":"sort","by":"count","order":"desc"},{"action":"limit","n":10}]}

Q: Which merchant has the highest approval rate?
{"intent":"top approval rate","steps":[{"action":"group","by":"Merchant Name","metrics":[{"name":"approval_rate","type":"ratio","column":"Status","equals":"Approved"}]},{"action":"sort","by":"approval_rate","order":"desc"},{"action":"limit","n":1}]}

Q: Top 5 merchants among EBC cards with approval rate above 80%
{"intent":"top EBC merchants by approval rate","steps":[{"action":"filter","conditions":[{"column":"Card Type","op":"eq","value":"EBC"}]},{"action":"group","by":"Merchant Name","metrics":[{"name":"approval_rate","type":"ratio","column":"Status","equals":"Approved"}]},{"action":"filter","conditions":[{"column":"approval_rate","op":"gt","value":80}]},{"action":"sort","by":"approval_rate","order":"desc"},{"action":"limit","n":5}]}

Q: Compare approved vs declined by card type
{"intent":"compare","steps":[{"action":"compare","group_by":"Card Type","split_by":"Status","metric":{"type":"count"}}]}

Q: Summarize this spreadsheet
{"intent":"summary","steps":[{"action":"summary"}]}
"""

STOPWORDS = set(
    """a an the of to in on for with show find list all give me please get fetch
    display return what which where is are was were by and or vs versus top see do
    you your trends trend this that these those spreadsheet sheet data rows row
    column columns value values about how many number count total per each between
    above below over under than greater less more fewer most least at every having
    have has it its also only just among with that highest lowest rate""".split()
)


def _extract_json(text: str) -> Dict[str, Any]:
    text = text.strip()
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        text = match.group(0)
    return json.loads(text)


class Planner:
    def __init__(self, llm: LLMClient):
        self.llm = llm

    def plan(self, prompt: str, schema: Dict[str, Any]) -> Dict[str, Any]:
        if self.llm.available():
            try:
                plan = self._plan_with_llm(prompt, schema)
                plan["_engine"] = "gpt"
                return plan
            except (LLMUnavailable, ValueError, KeyError, json.JSONDecodeError):
                pass
        plan = heuristic_plan(prompt, schema)
        plan["_engine"] = "offline"
        return plan

    def _plan_with_llm(self, prompt: str, schema: Dict[str, Any]) -> Dict[str, Any]:
        user = (
            "SCHEMA:\n"
            + json.dumps(compact_for_llm(schema), default=str)
            + "\n\nQUESTION:\n"
            + prompt
        )
        raw = self.llm.chat(PLANNER_SYSTEM, user)
        plan = _extract_json(raw)
        if not isinstance(plan.get("steps"), list) or not plan["steps"]:
            raise ValueError("planner returned no steps")
        return plan


# ==========================================================================
# Offline (rule-based) planner
# ==========================================================================

def _tokens(text: str) -> List[str]:
    return re.findall(r"[A-Za-z0-9_]+", text)


def _name_tokens(name: str) -> List[str]:
    return [t.lower() for t in re.findall(r"[A-Za-z0-9]+", name)]


def _column_name_score(prompt_tokens: List[str], col: Dict[str, Any]) -> float:
    score = 0.0
    pt = [t.lower() for t in prompt_tokens]
    for nt in _name_tokens(col["name"]):
        if len(nt) < 3:
            continue
        for t in pt:
            if t == nt or t.startswith(nt) or nt.startswith(t):
                score += len(nt)
                break
    return score


def _find_group_column(
    text: str, columns: List[Dict[str, Any]], prefer_text: bool = True
) -> Optional[Dict[str, Any]]:
    pt = _tokens(text)
    best, best_score = None, 0.0
    for c in columns:
        base = _column_name_score(pt, c)
        if base <= 0:
            continue  # only a real name overlap qualifies (no spurious matches)
        s = base + (0.5 if prefer_text and c["type"] == "text" else 0.0)
        if s > best_score:
            best_score, best = s, c
    return best


def _best_numeric_column(
    text: str, columns: List[Dict[str, Any]]
) -> Optional[Dict[str, Any]]:
    numeric = [c for c in columns if c["type"] == "number"]
    if not numeric:
        return None
    pt = _tokens(text)
    best, best_score = None, 0.0
    for c in numeric:
        s = _column_name_score(pt, c)
        if s > best_score:
            best_score, best = s, c
    return best or numeric[0]


def _value_filters(prompt: str, columns: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Filters from prompt words that match known column values (longest first)."""
    low = " " + prompt.lower() + " "
    candidates = []
    for c in columns:
        if c["type"] != "text":
            continue
        for ex in c.get("values", []):
            exs = str(ex).strip()
            if len(exs) >= 2:
                candidates.append((len(exs), c["name"], exs))
    candidates.sort(reverse=True)

    found, used = [], set()
    for _, col_name, exs in candidates:
        if col_name in used:
            continue
        if re.search(r"(?<![A-Za-z0-9])" + re.escape(exs.lower()) + r"(?![A-Za-z0-9])", low):
            found.append({"column": col_name, "op": "eq", "value": exs})
            used.add(col_name)
    return found


_NUM_PATTERNS = [
    (r"at least\s*\$?([0-9][0-9,\.]*)", "gte"),
    (r"at most\s*\$?([0-9][0-9,\.]*)", "lte"),
    (r"(?:greater than|more than|above|over|exceeds|bigger than)\s*\$?([0-9][0-9,\.]*)", "gt"),
    (r"(?:less than|fewer than|below|under|smaller than)\s*\$?([0-9][0-9,\.]*)", "lt"),
    (r">=\s*\$?([0-9][0-9,\.]*)", "gte"),
    (r"<=\s*\$?([0-9][0-9,\.]*)", "lte"),
    (r">\s*\$?([0-9][0-9,\.]*)", "gt"),
    (r"<\s*\$?([0-9][0-9,\.]*)", "lt"),
]


def _numeric_filters(prompt: str, columns: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    low = prompt.lower()
    for pat, op in _NUM_PATTERNS:
        m = re.search(pat, low)
        if m:
            num = to_number(m.group(1))
            col = _best_numeric_column(prompt, columns)
            if col and num is not None:
                return [{"column": col["name"], "op": op, "value": num}]
    return []


def _prefix_value_filters(
    prompt: str, columns: List[Dict[str, Any]], exclude: Optional[str] = None
) -> List[Dict[str, Any]]:
    cols = [c for c in columns if c["name"] != exclude]
    conds = _value_filters(prompt, cols) + _numeric_filters(prompt, cols)
    if conds:
        return [{"action": "filter", "logic": "and", "conditions": conds}]
    return []


def _strong_identifier(prompt: str) -> Optional[str]:
    m = re.search(r"[\"']([^\"']+)[\"']", prompt)
    if m:
        return m.group(1).strip()
    cands = [
        t for t in _tokens(prompt)
        if t.lower() not in STOPWORDS
        and ("_" in t or (re.search(r"[A-Za-z]", t) and re.search(r"[0-9]", t)))
    ]
    return max(cands, key=len) if cands else None


def _prefix_search(prompt: str, steps: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    sid = _strong_identifier(prompt)
    if sid:
        return [{"action": "search", "value": sid}] + steps
    return steps


def _word_after(low: str, keywords: List[str]) -> Optional[str]:
    for kw in keywords:
        m = re.search(re.escape(kw) + r"\s+([A-Za-z0-9_]+)", low)
        if m:
            return m.group(1)
    return None


def _extract_search_term(prompt: str) -> Optional[str]:
    m = re.search(r"[\"']([^\"']+)[\"']", prompt)
    if m:
        return m.group(1).strip()
    cands = []
    for t in _tokens(prompt):
        if t.lower() in STOPWORDS:
            continue
        if re.search(r"[0-9_]", t) or any(ch.isupper() for ch in t[1:]):
            cands.append(t)
    if cands:
        return max(cands, key=len)
    rest = [t for t in _tokens(prompt) if t.lower() not in STOPWORDS and len(t) > 3]
    return max(rest, key=len) if rest else None


def _find_value_by_word(
    word: str, columns: List[Dict[str, Any]]
) -> Optional[tuple]:
    """Match a word like 'approval' to a column value like 'Approved' (by prefix)."""
    w = word.lower()
    for c in columns:
        if c["type"] != "text":
            continue
        for v in c.get("values", []):
            vl = str(v).lower()
            if vl == w or vl.startswith(w[:4]) or w.startswith(vl[:5]):
                return c["name"], str(v)
    return None


def _build_rate_query(
    prompt: str, columns: List[Dict[str, Any]]
) -> Optional[Dict[str, Any]]:
    """Handle ratio/percentage questions, e.g.
    'which merchant has the highest approval rate' or
    'top 5 merchants among EBC with approval rate above 80%'."""
    low = prompt.lower()
    if not any(w in low for w in ("rate", "percentage", "percent", "proportion", "share")):
        return None

    m = re.search(r"([a-z]+)\s+(?:rate|percentage|percent|proportion|share)", low)
    if not m:
        return None
    target = _find_value_by_word(m.group(1), columns)
    if not target:
        return None
    status_col, status_val = target

    steps: List[Dict[str, Any]] = []
    # pre-filters (e.g. "among EBC"), excluding the status column
    pre = _value_filters(prompt, [c for c in columns if c["name"] != status_col])
    if pre:
        steps.append({"action": "filter", "logic": "and", "conditions": pre})

    # group column: from "by/per/which X", else best-matching text column
    gcol = None
    bym = re.search(
        r"(?:by|per|for each|which|among|across)\s+([a-z0-9_ ]+?)"
        r"(?:\s+(?:has|have|with|that|above|below|is|are|cards?)|$)",
        low,
    )
    pool = [c for c in columns if c["name"] != status_col]
    if bym:
        g = _find_group_column(bym.group(1), pool)
        if g:
            gcol = g["name"]
    if not gcol:
        g = _find_group_column(prompt, pool)
        if g:
            gcol = g["name"]
    if not gcol:
        return None

    metric_name = re.sub(r"\s+", "_", f"{status_val}_rate".strip("_")).lower()
    steps.append({
        "action": "group",
        "by": gcol,
        "metrics": [
            {"name": "count", "type": "count"},
            {"name": metric_name, "type": "ratio", "column": status_col, "equals": status_val},
        ],
    })

    # Min support: ignore groups too small for a rate to be meaningful
    # (otherwise a single approved row shows as 100%).
    steps.append({"action": "filter", "conditions": [
        {"column": "count", "op": "gte", "value": 3}]})

    # HAVING on the rate
    if any(w in low for w in ("below", "under", "less than", "at most")):
        hm = re.search(r"(?:below|under|less than|at most)\s*([0-9]+)", low)
        if hm:
            steps.append({"action": "filter", "conditions": [
                {"column": metric_name, "op": "lt", "value": float(hm.group(1))}]})
    else:
        hm = re.search(r"(?:above|over|greater than|more than|at least)\s*([0-9]+)", low)
        if hm:
            steps.append({"action": "filter", "conditions": [
                {"column": metric_name, "op": "gt", "value": float(hm.group(1))}]})

    order = "asc" if any(w in low for w in ("lowest", "least", "bottom", "worst")) else "desc"
    steps.append({"action": "sort", "by": metric_name, "order": order})

    tm = re.search(r"top\s+(\d+)", low)
    if tm:
        steps.append({"action": "limit", "n": int(tm.group(1))})
    elif any(w in low for w in ("highest", "lowest", "which", "most", "best", "worst", "max", "top")):
        steps.append({"action": "limit", "n": 1})

    return {"intent": f"{metric_name} by {gcol}", "steps": steps}


def _build_compare(
    prompt: str, columns: List[Dict[str, Any]]
) -> Optional[Dict[str, Any]]:
    low = prompt.lower()
    val_a = val_b = by_name = None
    m = re.search(
        r"compare\s+(.+?)\s+(?:vs\.?|versus|and)\s+([a-z0-9_ ]+?)(?:\s+by\s+(.+))?$", low
    )
    if m:
        val_a = m.group(1).strip().split()[-1]
        val_b = m.group(2).strip().split()[0]
        by_name = (m.group(3) or "").strip()
    else:
        m2 = re.search(r"([a-z0-9_]+)\s+(?:vs\.?|versus)\s+([a-z0-9_]+)", low)
        if m2:
            val_a, val_b = m2.group(1), m2.group(2)
        bym = re.search(r"\bby\s+(.+)$", low)
        if bym:
            by_name = bym.group(1).strip()

    split_col = None
    if val_a and val_b:
        for c in columns:
            if c["type"] != "text":
                continue
            vals = [str(v).lower() for v in c.get("values", [])]
            if any(val_a in v for v in vals) and any(val_b in v for v in vals):
                split_col = c["name"]
                break

    group_col = None
    if by_name:
        gc = _find_group_column(by_name, columns)
        if gc:
            group_col = gc["name"]
    if not group_col:
        gc = _find_group_column(prompt, [c for c in columns if c["name"] != split_col])
        if gc:
            group_col = gc["name"]

    metric = {"type": "count"}
    nc = _best_numeric_column(prompt, columns)
    if any(w in low for w in ("average", "avg", "mean")) and nc:
        metric = {"type": "avg", "column": nc["name"]}
    elif any(w in low for w in ("sum", "total")) and nc:
        metric = {"type": "sum", "column": nc["name"]}

    if split_col and group_col:
        return {
            "intent": f"compare {split_col} across {group_col}",
            "steps": [{"action": "compare", "split_by": split_col,
                       "group_by": group_col, "metric": metric}],
        }
    return None


def _grouped_metric(
    prompt: str, columns: List[Dict[str, Any]]
) -> Optional[Dict[str, Any]]:
    low = prompt.lower()
    m = re.search(r"\bby\s+([a-z0-9_ ]+?)\s*$", low)
    if not m:
        return None
    gcol = _find_group_column(m.group(1), columns)
    if not gcol:
        return None

    if any(w in low for w in ("average", "avg", "mean")):
        mtype = "avg"
    elif any(w in low for w in ("sum", "total")):
        mtype = "sum"
    elif "median" in low:
        mtype = "median"
    elif "max" in low or "maximum" in low or "highest" in low:
        mtype = "max"
    elif "min" in low or "minimum" in low or "lowest" in low:
        mtype = "min"
    else:
        mtype = "count"

    metric: Dict[str, Any] = {"type": mtype}
    if mtype != "count":
        nc = _best_numeric_column(prompt, columns)
        if nc:
            metric["column"] = nc["name"]
        else:
            metric = {"type": "count"}

    steps = _prefix_value_filters(prompt, columns, exclude=gcol["name"])
    steps.append({"action": "group", "by": gcol["name"], "metrics": [metric]})
    return {"intent": f"{metric['type']} by {gcol['name']}", "steps": steps}


_STAT_WORDS = (
    "average", "avg", "mean", "median", "min", "max", "minimum", "maximum",
    "sum", "total", "standard deviation", "stdev", "statistics",
)


def heuristic_plan(prompt: str, schema: Dict[str, Any]) -> Dict[str, Any]:
    columns = schema.get("columns", [])
    low = prompt.lower().strip()
    vfs = _value_filters(prompt, columns)

    # 1. Summary / trends.
    if any(k in low for k in
           ("summarize", "summary", "overview", "describe", "trend", "tell me about")):
        return {"intent": "summary", "steps": [{"action": "summary"}]}

    # 2. Ratio / rate (composable: filter -> group(ratio) -> having -> sort -> limit).
    rate = _build_rate_query(prompt, columns)
    if rate:
        return rate

    # 3. Comparison.
    if "compare" in low or " vs " in low or "versus" in low:
        plan = _build_compare(prompt, columns)
        if plan:
            return plan

    # 4. Top N (with optional pre-filter, e.g. "by approved count").
    m = re.search(r"top\s+(\d+)", low)
    if m or low.startswith("top "):
        n = int(m.group(1)) if m else 10
        col = _find_group_column(prompt, columns)
        if col:
            steps = _prefix_value_filters(prompt, columns, exclude=col["name"])
            steps.append({"action": "group", "by": col["name"],
                          "metrics": [{"name": "count", "type": "count"}],
                          "limit": n})
            return {"intent": f"top {n} {col['name']}", "steps": steps}

    # 5. Grouped metric: "<metric> X by Y".
    gm = _grouped_metric(prompt, columns)
    if gm:
        return gm

    # 6. Single-column statistics (no "by").
    if any(w in low for w in _STAT_WORDS):
        col = _best_numeric_column(prompt, columns)
        if col:
            return {"intent": f"statistics on {col['name']}",
                    "steps": _prefix_search(
                        prompt, [{"action": "statistics", "column": col["name"]}])}

    # 7. Distinct / list / unique  (defer to filtering when concrete values present).
    if any(k in low for k in ("distinct", "unique", "list", "what are the", "which")):
        if "contain" in low:
            col = _find_group_column(prompt, columns)
            val = _word_after(low, ["containing", "contains", "contain"])
            if col and val:
                return {"intent": f"{col['name']} containing {val}",
                        "steps": [{"action": "filter", "conditions": [
                            {"column": col["name"], "op": "contains", "value": val}]}]}
        if vfs:
            return {"intent": "filter rows",
                    "steps": [{"action": "filter", "logic": "and", "conditions": vfs}]}
        col = _find_group_column(prompt, columns)
        if col:
            return {"intent": f"distinct {col['name']}",
                    "steps": _prefix_search(
                        prompt, [{"action": "distinct", "column": col["name"]}])}

    # 8. Explicit search.
    if any(k in low for k in ("find", "search", "locate", "look up", "where is")):
        val = _extract_search_term(prompt)
        if val:
            return {"intent": f"search {val}",
                    "steps": [{"action": "search", "value": val}]}

    # 9. Filters (value matches + numeric conditions).
    conds = vfs + _numeric_filters(prompt, columns)
    if conds:
        return {"intent": "filter rows",
                "steps": [{"action": "filter", "logic": "and", "conditions": conds}]}

    # 10. Count / how many.
    if low.startswith("count") or "how many" in low or "number of" in low:
        col = _find_group_column(prompt, columns)
        if col:
            return {"intent": f"count by {col['name']}",
                    "steps": [{"action": "group", "by": col["name"],
                               "metrics": [{"name": "count", "type": "count"}]}]}

    # 11. Fallback: search by the most distinctive token, else summarise.
    val = _extract_search_term(prompt)
    if val:
        return {"intent": f"search {val}",
                "steps": [{"action": "search", "value": val}]}
    return {"intent": "summary", "steps": [{"action": "summary"}]}
