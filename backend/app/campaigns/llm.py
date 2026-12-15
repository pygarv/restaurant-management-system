"""A small client for any OpenAI-compatible chat API, plus a fake for tests."""

from __future__ import annotations

import json
import logging
from typing import Any, Protocol

import httpx

from app.config import get_settings
from app.core.errors import DomainError, Unprocessable

log = logging.getLogger("rms.llm")


class LLMError(DomainError):
    status = 502
    code = "llm_unavailable"


class LLM(Protocol):
    async def complete_json(self, system: str, user: str) -> dict[str, Any]: ...


class OpenAICompatible:
    """Calls {base_url}/chat/completions and asks for a JSON object back."""

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self._client = client

    async def complete_json(self, system: str, user: str) -> dict[str, Any]:
        settings = get_settings()
        if not settings.llm_base_url:
            raise Unprocessable("The AI planner is not configured", code="llm_not_configured")
        headers = {}
        if settings.llm_api_key:
            headers["Authorization"] = f"Bearer {settings.llm_api_key.get_secret_value()}"
        body = {
            "model": settings.llm_model,
            "temperature": 0.4,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        url = settings.llm_base_url.rstrip("/") + "/chat/completions"
        try:
            client = self._client or httpx.AsyncClient(timeout=60)
            response = await client.post(url, json=body, headers=headers)
            response.raise_for_status()
            text = response.json()["choices"][0]["message"]["content"]
            data = json.loads(text)
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
            log.warning("llm call failed: %s", exc)
            raise LLMError("The AI service did not give a usable answer") from exc
        if not isinstance(data, dict):
            raise LLMError("The AI service did not give a usable answer")
        return data


class FakeLLM:
    """Returns a fixed answer and remembers what it was asked."""

    def __init__(self, payload: dict[str, Any] | None = None) -> None:
        self.payload = payload if payload is not None else {"campaigns": []}
        self.calls: list[tuple[str, str]] = []

    async def complete_json(self, system: str, user: str) -> dict[str, Any]:
        self.calls.append((system, user))
        return self.payload


_llm: LLM | None = None


def get_llm() -> LLM:
    global _llm
    if _llm is None:
        _llm = OpenAICompatible()
    return _llm


def set_llm(llm: LLM | None) -> None:
    """Swap the client, for tests."""
    global _llm
    _llm = llm
