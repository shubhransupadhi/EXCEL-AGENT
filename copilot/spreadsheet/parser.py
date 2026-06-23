"""Spreadsheet -> generic records.

Reads an .xlsx file into a list of dicts mapping header -> value. Fully
generic: it makes no assumption about what columns mean.

It also handles UNSTRUCTURED sheets: if the first row doesn't look like a
header row (e.g. it's already data, or numbers), the columns are auto-named
"Column 1", "Column 2", ... and no data row is lost.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

# openpyxl is imported lazily inside the file-reading functions so that the
# in-app integrations (LibreOffice / Excel macros) can reuse records_from_rows
# and the engine without openpyxl installed in the host's bundled Python.
from .schema import to_number


def _clean(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    return value


def _dedup_headers(headers: List[str]) -> List[str]:
    seen: Dict[str, int] = {}
    out: List[str] = []
    for h in headers:
        if h in seen:
            seen[h] += 1
            out.append(f"{h} ({seen[h]})")
        else:
            seen[h] = 0
            out.append(h)
    return out


def _looks_like_header(cells: List[Any]) -> bool:
    """Heuristic: a header row is mostly short, unique, non-numeric text."""
    non_empty = [c for c in cells if str(c).strip() != ""]
    if not non_empty:
        return False
    numeric = sum(1 for c in non_empty if to_number(c) is not None)
    if numeric > len(non_empty) * 0.4:
        return False  # lots of numbers -> probably data, not a header
    texts = [str(c) for c in non_empty]
    if len(set(t.lower() for t in texts)) < len(texts):
        return False  # duplicate labels -> unlikely to be a header row
    # Headers are usually concise.
    if any(len(t) > 60 for t in texts):
        return False
    return True


def records_from_rows(
    raw_rows: List[List[Any]],
) -> Tuple[List[str], List[Dict[str, Any]]]:
    """Turn a raw grid of cells (list of rows) into (headers, records).

    Shared by the file parser and the in-Excel integration so both use the
    exact same header detection and unstructured-sheet handling.
    """
    rows_iter = iter(raw_rows)

    # Find the first non-empty row.
    first_cells: List[Any] = []
    for raw in rows_iter:
        if raw is None:
            continue
        cells = [_clean(c) for c in raw]
        if any(str(c) != "" for c in cells):
            first_cells = cells
            break

    records: List[Dict[str, Any]] = []
    if _looks_like_header(first_cells):
        headers = [
            str(c) if str(c) != "" else f"Column {i + 1}"
            for i, c in enumerate(first_cells)
        ]
    else:
        # Unstructured sheet: synthesise headers and keep the first row
        # as data so nothing is dropped.
        width = max(len(first_cells), 1)
        headers = [f"Column {i + 1}" for i in range(width)]
        if first_cells:
            records.append(
                {headers[i]: (first_cells[i] if i < len(first_cells) else "")
                 for i in range(width)}
            )
    headers = _dedup_headers(headers)

    for raw in rows_iter:
        if raw is None:
            continue
        cells = [_clean(c) for c in raw]
        if all(str(c) == "" for c in cells):
            continue
        records.append(
            {h: (cells[i] if i < len(cells) else "") for i, h in enumerate(headers)}
        )

    return headers, records


def build_records(
    path: str, sheet_name: Optional[str] = None
) -> Tuple[List[str], List[Dict[str, Any]]]:
    import openpyxl

    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    try:
        if sheet_name and sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
        else:
            ws = wb[wb.sheetnames[0]]
        raw_rows = list(ws.iter_rows(values_only=True))
    finally:
        wb.close()

    return records_from_rows(raw_rows)


def list_sheets(path: str) -> List[str]:
    import openpyxl

    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    try:
        return list(wb.sheetnames)
    finally:
        wb.close()
