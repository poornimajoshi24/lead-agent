"""Tiny client for any OpenAI-compatible chat API (OpenAI, Groq, Gemini, Ollama...).
Only one function on purpose: send messages + tools, get the reply message back."""
from typing import Optional

import httpx

from . import config


class LLMError(Exception):
    """Anything that went wrong talking to the LLM (timeout, bad key, bad reply)."""


class LLMClient:
    def __init__(self, api_key: Optional[str] = None, base_url: Optional[str] = None,
                 model: Optional[str] = None, timeout: Optional[float] = None):
        self.api_key = config.LLM_API_KEY if api_key is None else api_key
        self.base_url = (base_url or config.LLM_BASE_URL).rstrip("/")
        self.model = model or config.LLM_MODEL
        self.timeout = timeout or config.LLM_TIMEOUT_SECONDS

    @property
    def enabled(self) -> bool:
        return bool(self.api_key)

    def chat(self, messages: list[dict], tools: list[dict]) -> dict:
        try:
            r = httpx.post(
                f"{self.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={"model": self.model, "messages": messages, "tools": tools,
                      "tool_choice": "auto", "temperature": 0},
                timeout=self.timeout,
            )
        except httpx.TimeoutException:
            raise LLMError(f"timed out after {self.timeout}s")
        except httpx.HTTPError as e:
            raise LLMError(f"network error: {e}")
        if r.status_code >= 400:
            raise LLMError(f"HTTP {r.status_code}: {r.text[:200]}")
        try:
            return r.json()["choices"][0]["message"]
        except (ValueError, KeyError, IndexError):
            raise LLMError("unexpected response shape")
