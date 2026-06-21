"""The Frame -- the single data structure threaded through the pipeline.

Every engine operation takes a Frame and returns a Frame. A Frame can be
the raw spreadsheet, a filtered subset, or a derived table (groups, a
cross-tab, a stats table). Because the type never changes, operations
compose without limit:

    filter -> group(ratio) -> filter(HAVING) -> sort -> limit

is just five Frame -> Frame steps. This is the "mini-pandas" core the
senior review asked for.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List


@dataclass
class Frame:
    columns: List[str]
    rows: List[Dict[str, Any]]
    # What this frame represents, used only for nice titles/narration:
    # rows | group | distinct | compare | statistics | summary
    kind: str = "rows"
    meta: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_records(cls, headers: List[str], records: List[Dict[str, Any]]) -> "Frame":
        return cls(columns=list(headers), rows=list(records), kind="rows", meta={})

    def __len__(self) -> int:
        return len(self.rows)
