"""Conversational session -- the agent's context window.

A CopilotSession loads a spreadsheet ONCE and then answers a stream of
questions, remembering the conversation so far. That memory is what turns
the one-shot CLI into an agent:

  * History of every (question -> plan -> result) turn in the session.
  * The rows produced by the previous turn, so a follow-up such as
    "now only the EBC ones" refines the PREVIOUS result instead of the
    whole sheet.

Both the terminal agent (`agent.py`) and the desktop window (`agent_gui.py`)
are thin shells around this class.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .config import Config
from .dashboard.report import build_table
from .dashboard.writer import write_report
from .engine.frame import Frame
from .engine.pipeline import execute_pipeline
from .llm.client import LLMClient
from .llm.planner import Planner
from .llm.summarizer import narrate
from .spreadsheet.parser import build_records
from .spreadsheet.schema import discover_schema

# Phrases that mean "keep working on the previous answer".
_FOLLOWUP_PREFIXES = ("now ", "also ", "and ", "then ", "just ")
_FOLLOWUP_MARKERS = (
    "those", "these", "them", "that result", "from that", "within that",
    "of those", "of these", "refine", "narrow", "drill", "same result",
)


@dataclass
class Turn:
    question: str
    plan: Dict[str, Any]
    frame: Frame
    narrative: str
    table_title: str
    table: List[List[Any]]
    trace: List[str]
    followup: bool = False


class CopilotSession:
    def __init__(
        self,
        path: str,
        sheet: Optional[str] = None,
        config: Optional[Config] = None,
    ):
        self.config = config or Config.from_env()
        self.llm = LLMClient(self.config)
        self.planner = Planner(self.llm)
        self.history: List[Turn] = []
        self.load(path, sheet)

    # -- loading -----------------------------------------------------------

    def load(self, path: str, sheet: Optional[str] = None) -> Dict[str, Any]:
        self.path = path
        self.sheet = sheet
        self.headers, self.records = build_records(path, sheet)
        self.schema = discover_schema(self.headers, self.records)
        self.history = []
        return self.schema

    @property
    def engine_label(self) -> str:
        return "internal GPT model" if self.llm.available() else "offline planner"

    # -- the conversation --------------------------------------------------

    def _is_followup(self, question: str) -> bool:
        low = question.lower().strip()
        if low.startswith(_FOLLOWUP_PREFIXES):
            return True
        return any(m in low for m in _FOLLOWUP_MARKERS)

    def ask(self, question: str) -> Turn:
        """Answer one question, using prior context when it's a follow-up."""
        base: Any = Frame.from_records(self.headers, self.records)
        followup = False
        if self.history and self._is_followup(question):
            prev = self.history[-1].frame
            if prev is not None and len(prev) > 0:
                base = prev
                followup = True

        # On a follow-up the working frame may have NEW columns (e.g. a
        # "count" or "approval_rate" produced by a previous group). Plan
        # against the frame's own schema so conditions like "above 50" target
        # the right column; otherwise plan against the full-sheet schema.
        plan_schema = self.schema
        if followup:
            plan_schema = discover_schema(base.columns, base.rows)
        plan = self.planner.plan(question, plan_schema)
        exec_result = execute_pipeline(base, plan, schema=self.schema)
        frame = exec_result["frame"]
        narrative = narrate(self.llm, question, plan, frame, self.schema)
        title, table = build_table(frame, plan.get("intent", ""))

        turn = Turn(
            question=question,
            plan=plan,
            frame=frame,
            narrative=narrative,
            table_title=title,
            table=table,
            trace=exec_result["trace"],
            followup=followup,
        )
        self.history.append(turn)
        return turn

    # -- saving / introspection -------------------------------------------

    def save_last(
        self, output: Optional[str] = None, inplace: bool = False
    ) -> str:
        if not self.history:
            raise ValueError("Nothing to save yet -- ask a question first.")
        t = self.history[-1]
        return write_report(
            self.path,
            question=t.question,
            plan=t.plan,
            narrative=t.narrative,
            table_title=t.table_title,
            table=t.table,
            trace=t.trace,
            engine=t.plan.get("_engine", "offline"),
            inplace=inplace,
            output=output,
        )

    def context_summary(self) -> str:
        """A human-readable view of what the agent currently remembers."""
        lines = [
            f"File    : {self.path}",
            f"Shape   : {self.schema['row_count']} rows x {len(self.headers)} columns",
            f"Planner : {self.engine_label}",
            f"Turns   : {len(self.history)}",
        ]
        if self.history:
            lines.append("Recent  :")
            for i, t in enumerate(self.history[-5:], 1):
                tag = " (follow-up)" if t.followup else ""
                lines.append(
                    f"   {i}. {t.question} -> {t.plan.get('intent', '')} "
                    f"[{len(t.frame)} rows]{tag}"
                )
        return "\n".join(lines)
