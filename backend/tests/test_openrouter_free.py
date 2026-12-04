"""OpenRouter provider: free models only, used first, no key means no network call."""

import asyncio
import os
import sys
from pathlib import Path

for k in ("OPENROUTER_API_KEY", "GEMINI_API_KEY", "MISTRAL_API_KEY"):
    os.environ.pop(k, None)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for name in list(sys.modules):
    if name == "app" or name.startswith("app."):
        del sys.modules[name]

import pytest  # noqa: E402

from app import ai_providers  # noqa: E402


def test_default_model_is_free() -> None:
    assert ai_providers.OPENROUTER_MODEL.endswith(":free")


def test_no_key_uses_demo_text_without_a_network_call(monkeypatch) -> None:
    async def boom(*a, **k):
        raise AssertionError("network call made without a key")

    monkeypatch.setattr(ai_providers, "_openrouter", boom)
    text = asyncio.run(ai_providers.generate_text("hi", purpose="summary"))
    assert text.startswith("Demo summary")


def test_key_set_calls_openrouter_first(monkeypatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    seen = []

    async def fake(prompt, key):
        seen.append(key)
        return "from openrouter"

    monkeypatch.setattr(ai_providers, "_openrouter", fake)
    assert asyncio.run(ai_providers.generate_text("hi", purpose="summary")) == "from openrouter"
    assert seen == ["test-key"]


def test_paid_model_is_refused_before_any_request(monkeypatch) -> None:
    monkeypatch.setattr(ai_providers, "OPENROUTER_MODEL", "openai/gpt-4o")
    with pytest.raises(ValueError):
        asyncio.run(ai_providers._openrouter("hi", "test-key"))


def test_openrouter_error_without_other_keys_raises(monkeypatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setattr(ai_providers, "MAX_ATTEMPTS", 1)

    async def fail(prompt, key):
        raise RuntimeError("rate limited")

    monkeypatch.setattr(ai_providers, "_openrouter", fail)
    with pytest.raises(RuntimeError):
        asyncio.run(ai_providers.generate_text("hi", purpose="summary"))
