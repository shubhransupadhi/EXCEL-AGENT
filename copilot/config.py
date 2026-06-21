"""Configuration for the Copilot.

All settings come from environment variables so the tool needs no code
changes to point at the company's internal GPT model. Until those env
vars are set, the Copilot runs fully offline using the built-in planner.
"""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass
class Config:
    # Internal GPT model connection (OpenAI-compatible by default).
    # Leave blank to run fully offline with the built-in heuristic planner.
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = "internal-gpt"

    # Guardrails for the GPT call.
    max_tokens: int = 1024
    request_timeout: int = 60
    max_retries: int = 3

    @property
    def llm_enabled(self) -> bool:
        """The real model is used only when both URL and key are present."""
        return bool(self.llm_base_url and self.llm_api_key)

    @classmethod
    def from_env(cls) -> "Config":
        return cls(
            llm_base_url=os.environ.get("COPILOT_LLM_BASE_URL", "").strip(),
            llm_api_key=os.environ.get("COPILOT_LLM_API_KEY", "").strip(),
            llm_model=os.environ.get("COPILOT_LLM_MODEL", "internal-gpt").strip(),
            max_tokens=_int_env("COPILOT_MAX_TOKENS", 1024),
            request_timeout=_int_env("COPILOT_TIMEOUT", 60),
            max_retries=_int_env("COPILOT_MAX_RETRIES", 3),
        )


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except (TypeError, ValueError):
        return default
