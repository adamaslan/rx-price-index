"""Retry policy: retry what can succeed on a retry, stop on what cannot."""

import asyncio
import os
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import ai_providers  # noqa: E402


def _run_against(statuses: list[int], monkeypatch) -> int:
    seen = []

    def handler(request):
        seen.append(1)
        code = statuses[min(len(seen), len(statuses)) - 1]
        body = {"choices": [{"message": {"content": "ok"}}]} if code == 200 else {"error": "x"}
        return httpx.Response(code, json=body, headers={"retry-after": "0"})

    monkeypatch.setenv("OPENROUTER_API_KEY", "test")
    monkeypatch.setattr(ai_providers, "MAX_ATTEMPTS", 3)
    monkeypatch.setattr(ai_providers, "_client", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    try:
        asyncio.run(ai_providers.generate_text("hi", purpose="test"))
    except httpx.HTTPStatusError:
        pass
    return len(seen)


def test_auth_errors_are_not_retried(monkeypatch) -> None:
    assert _run_against([401], monkeypatch) == 1


def test_rate_limits_are_retried_then_succeed(monkeypatch) -> None:
    assert _run_against([429, 503, 200], monkeypatch) == 3
