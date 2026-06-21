"""Internal GPT model wrapper.

This is the ONE place that talks to the company's internal GPT model.
It speaks the OpenAI-compatible chat format by default. If your internal
model uses a different request/response shape, this is the only file you
need to adapt -- nothing else in the codebase calls the model directly.

Until COPILOT_LLM_BASE_URL and COPILOT_LLM_API_KEY are set, `available()`
returns False and the rest of the system falls back to the offline planner.
"""

from __future__ import annotations

import time

from ..config import Config


class LLMUnavailable(Exception):
    """Raised when the model is not configured or the request keeps failing."""


class LLMClient:
    def __init__(self, config: Config):
        self.config = config

    def available(self) -> bool:
        return self.config.llm_enabled

    def chat(self, system: str, user: str) -> str:
        if not self.available():
            raise LLMUnavailable("No internal GPT endpoint configured.")

        # Imported lazily so the tool runs offline without `requests` installed.
        import requests

        url = self.config.llm_base_url.rstrip("/") + "/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.config.llm_api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.config.llm_model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "max_tokens": self.config.max_tokens,
            "temperature": 0,
        }

        last_err: Exception | None = None
        for attempt in range(self.config.max_retries):
            try:
                resp = requests.post(
                    url,
                    json=payload,
                    headers=headers,
                    timeout=self.config.request_timeout,
                )
                resp.raise_for_status()
                data = resp.json()
                return data["choices"][0]["message"]["content"]
            except Exception as exc:  # noqa: BLE001 - retry on any transport error
                last_err = exc
                time.sleep(min(2 ** attempt, 8))

        raise LLMUnavailable(
            f"GPT request failed after {self.config.max_retries} attempts: {last_err}"
        )
