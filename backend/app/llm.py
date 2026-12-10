"""Tiny client for any OpenAI-compatible chat API (OpenAI, Groq, Gemini, Ollama...).
One job: send messages + tools, get the reply message back.

- Rate limits: on HTTP 429 (or a 5xx) it waits for the server's `retry-after` and tries again.
- Usage: counts calls, tokens and time, so every agent run can show what it cost.
"""
import time
from typing import Optional

import httpx

from . import config

RETRY_STATUSES = {429, 500, 502, 503}
MAX_ATTEMPTS = 4
MAX_WAIT_SECONDS = 30


class LLMError(Exception):
    """Anything that went wrong talking to the LLM (timeout, bad key, bad reply)."""


class LLMClient:
    def __init__(self, api_key: Optional[str] = None, base_url: Optional[str] = None,
                 model: Optional[str] = None, timeout: Optional[float] = None, sleep=time.sleep):
        self.api_key = config.LLM_API_KEY if api_key is None else api_key
        self.base_url = (base_url or config.LLM_BASE_URL).rstrip("/")
        self.model = model or config.LLM_MODEL
        self.timeout = timeout or config.LLM_TIMEOUT_SECONDS
        self._sleep = sleep
        self.reset_usage()

    @property
    def enabled(self) -> bool:
        return bool(self.api_key)

    def reset_usage(self) -> None:
        self.usage = {"llm_calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "retries": 0, "seconds": 0.0}

    def chat(self, messages: list[dict], tools: list[dict]) -> dict:
        body = {"model": self.model, "messages": messages, "tools": tools, "tool_choice": "auto", "temperature": 0}
        start = time.monotonic()
        try:
            for attempt in range(1, MAX_ATTEMPTS + 1):
                r = self._post(body)
                if r.status_code in RETRY_STATUSES and attempt < MAX_ATTEMPTS:
                    self.usage["retries"] += 1
                    self._sleep(_wait_seconds(r, attempt))
                    continue
                break
        finally:
            self.usage["seconds"] = round(self.usage["seconds"] + time.monotonic() - start, 2)

        if r.status_code >= 400:
            raise LLMError(f"HTTP {r.status_code}: {r.text[:200]}")
        try:
            data = r.json()
            message = data["choices"][0]["message"]
        except (ValueError, KeyError, IndexError, TypeError):
            raise LLMError("unexpected response shape")
        u = data.get("usage") or {}
        self.usage["llm_calls"] += 1
        self.usage["prompt_tokens"] += u.get("prompt_tokens", 0)
        self.usage["completion_tokens"] += u.get("completion_tokens", 0)
        return message

    def _post(self, body):
        try:
            return httpx.post(f"{self.base_url}/chat/completions",
                              headers={"Authorization": f"Bearer {self.api_key}"},
                              json=body, timeout=self.timeout)
        except httpx.TimeoutException:
            raise LLMError(f"timed out after {self.timeout}s")
        except httpx.HTTPError as e:
            raise LLMError(f"network error: {e}")


def _wait_seconds(r, attempt: int) -> float:
    """Use the server's retry-after if given, else back off 2s, 4s, 8s."""
    try:
        wait = float(r.headers.get("retry-after"))
    except (TypeError, ValueError, AttributeError):
        wait = 2 ** attempt
    return min(max(wait, 0.5), MAX_WAIT_SECONDS)
