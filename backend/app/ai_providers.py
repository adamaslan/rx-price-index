import asyncio
import logging
import os
from typing import Any

import httpx

from .runtime import APP_NAME, record_event


# Free OpenRouter models only: ids end in ":free". Checked against
# https://openrouter.ai/api/v1/models?max_price=0 on 2026-12-03. The free list changes, so override with OPENROUTER_MODEL.
OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "google/gemma-4-31b-it:free")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
MISTRAL_MODEL = os.getenv("MISTRAL_MODEL", "mistral-small-latest")
MAX_ATTEMPTS = int(os.getenv("AI_MAX_ATTEMPTS", "2"))
logger = logging.getLogger(APP_NAME)


def provider_status() -> dict[str, Any]:
    return {
        "openrouter_configured": bool(os.getenv("OPENROUTER_API_KEY")),
        "openrouter_model": OPENROUTER_MODEL,
        "gemini_configured": bool(os.getenv("GEMINI_API_KEY")),
        "mistral_configured": bool(os.getenv("MISTRAL_API_KEY")),
        "gemini_model": GEMINI_MODEL,
        "mistral_model": MISTRAL_MODEL,
        "max_attempts": MAX_ATTEMPTS,
    }


async def generate_text(prompt: str, *, purpose: str) -> str:
    openrouter_key = os.getenv("OPENROUTER_API_KEY")
    gemini_key = os.getenv("GEMINI_API_KEY")
    mistral_key = os.getenv("MISTRAL_API_KEY")
    # OpenRouter (free models) is tried first. The other providers run only if the user set their keys.
    others = bool(gemini_key or mistral_key)
    if openrouter_key:
        try:
            return await _with_retries(lambda: _openrouter(prompt, openrouter_key), "openrouter")
        except Exception as exc:
            record_event("ai_provider_fallback", level="warning", provider="openrouter", error=str(exc))
            if not others:
                raise
    if gemini_key:
        try:
            return await _with_retries(lambda: _gemini(prompt, gemini_key), "gemini")
        except Exception as exc:
            record_event("ai_provider_fallback", level="warning", provider="gemini", error=str(exc))
            if not mistral_key:
                raise
    if mistral_key:
        return await _with_retries(lambda: _mistral(prompt, mistral_key), "mistral")
    record_event("ai_demo_mode_used", level="warning", purpose=purpose)
    return f"Demo {purpose}: stale data and quota findings summarized with debugging next steps."


async def _openrouter(prompt: str, api_key: str) -> str:
    if not OPENROUTER_MODEL.endswith(":free"):
        # Never send a request to a paid model by mistake.
        raise ValueError(f"OPENROUTER_MODEL must be a free model (id ends with ':free'), got {OPENROUTER_MODEL!r}")
    payload = {"model": OPENROUTER_MODEL, "messages": [{"role": "user", "content": prompt}]}
    async with httpx.AsyncClient(timeout=45) as client:
        response = await client.post(
            "https://openrouter.ai/api/v1/chat/completions",
            json=payload,
            headers={"Authorization": f"Bearer {api_key}"},
        )
        response.raise_for_status()
        return response.json()["choices"][0]["message"]["content"]


async def _gemini(prompt: str, api_key: str) -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
    payload: dict[str, Any] = {"contents": [{"parts": [{"text": prompt}]}]}
    async with httpx.AsyncClient(timeout=45) as client:
        response = await client.post(url, json=payload, headers={"x-goog-api-key": api_key})
        response.raise_for_status()
        return response.json()["candidates"][0]["content"]["parts"][0]["text"]


async def _mistral(prompt: str, api_key: str) -> str:
    payload = {"model": MISTRAL_MODEL, "messages": [{"role": "user", "content": prompt}]}
    async with httpx.AsyncClient(timeout=45) as client:
        response = await client.post(
            "https://api.mistral.ai/v1/chat/completions",
            json=payload,
            headers={"Authorization": f"Bearer {api_key}"},
        )
        response.raise_for_status()
        return response.json()["choices"][0]["message"]["content"]


async def _with_retries(call, provider: str):
    last_exc: Exception | None = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        record_event("ai_provider_attempt", provider=provider, attempt=attempt)
        try:
            result = await call()
            record_event("ai_provider_success", provider=provider, attempt=attempt)
            return result
        except Exception as exc:
            last_exc = exc
            record_event("ai_provider_error", level="warning", provider=provider, attempt=attempt, error=str(exc))
            if attempt < MAX_ATTEMPTS:
                await asyncio.sleep(0.75 * attempt)
    raise last_exc  # type: ignore[misc]
