import asyncio
import logging
import os
from typing import Any

import httpx

from .runtime import APP_NAME, record_event


GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
MISTRAL_MODEL = os.getenv("MISTRAL_MODEL", "mistral-small-latest")
MAX_ATTEMPTS = int(os.getenv("AI_MAX_ATTEMPTS", "2"))
logger = logging.getLogger(APP_NAME)


def provider_status() -> dict[str, Any]:
    return {
        "gemini_configured": bool(os.getenv("GEMINI_API_KEY")),
        "mistral_configured": bool(os.getenv("MISTRAL_API_KEY")),
        "gemini_model": GEMINI_MODEL,
        "mistral_model": MISTRAL_MODEL,
        "max_attempts": MAX_ATTEMPTS,
    }


def ai_configured() -> bool:
    return bool(os.getenv("GEMINI_API_KEY") or os.getenv("MISTRAL_API_KEY"))


async def generate_text(prompt: str, *, purpose: str) -> str:
    # Callers check ai_configured() first and use the stub model otherwise.
    gemini_key = os.getenv("GEMINI_API_KEY")
    mistral_key = os.getenv("MISTRAL_API_KEY")
    if gemini_key:
        try:
            return await _with_retries(lambda: _gemini(prompt, gemini_key), "gemini")
        except Exception as exc:
            record_event("ai_provider_fallback", level="warning", provider="gemini", error=str(exc))
            if not mistral_key:
                raise
    if mistral_key:
        return await _with_retries(lambda: _mistral(prompt, mistral_key), "mistral")
    raise RuntimeError(f"no AI provider configured for {purpose}")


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
