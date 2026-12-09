import httpx
import pytest

from app.llm import LLMClient, LLMError


class Resp:
    def __init__(self, code, body):
        self.status_code, self._body, self.text = code, body, str(body)

    def json(self):
        return self._body


def test_sends_openai_format_and_returns_message(monkeypatch):
    seen = {}

    def fake_post(url, headers, json, timeout):
        seen.update(url=url, auth=headers["Authorization"], model=json["model"], tools=json["tools"])
        return Resp(200, {"choices": [{"message": {"content": "hi", "tool_calls": []}}]})

    monkeypatch.setattr(httpx, "post", fake_post)
    msg = LLMClient(api_key="k", base_url="https://api.groq.com/openai/v1/", model="m").chat([], [{"x": 1}])
    assert msg["content"] == "hi"
    assert seen == {"url": "https://api.groq.com/openai/v1/chat/completions", "auth": "Bearer k",
                    "model": "m", "tools": [{"x": 1}]}


@pytest.mark.parametrize("behaviour,expected", [
    (httpx.TimeoutException("slow"), "timed out"),
    (Resp(401, {"error": "bad key"}), "HTTP 401"),
    (Resp(200, {"nope": 1}), "unexpected response"),
])
def test_failures_become_llm_error(monkeypatch, behaviour, expected):
    def fake_post(*a, **k):
        if isinstance(behaviour, Exception):
            raise behaviour
        return behaviour
    monkeypatch.setattr(httpx, "post", fake_post)
    with pytest.raises(LLMError, match=expected):
        LLMClient(api_key="k").chat([], [])


def test_disabled_without_key():
    assert LLMClient(api_key="").enabled is False
