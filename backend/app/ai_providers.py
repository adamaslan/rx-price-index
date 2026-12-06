import asyncio
import logging
import os
from typing import Any

import httpx

from .runtime import APP_NAME, record_event


OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "nvidia/nemotron-3.5-lightning:free")
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
MAX_ATTEMPTS = int(os.getenv("AI_MAX_ATTEMPTS", "2"))
logger = logging.getLogger(APP_NAME)


def provider_status() -> dict[str, Any]:
    return {
        "openrouter_configured": bool(os.getenv("OPENROUTER_API_KEY")),
        "openrouter_model": OPENROUTER_MODEL,
        "max_attempts": MAX_ATTEMPTS,
    }


async def generate_text(prompt: str, *, purpose: str) -> str:
    openrouter_key = os.getenv("OPENROUTER_API_KEY")
    if openrouter_key:
        return await _with_retries(lambda: _openrouter(prompt, openrouter_key), "openrouter")
    record_event("ai_demo_mode_used", level="warning", purpose=purpose)
    return f"Demo {purpose}: stale data and quota findings summarized with debugging next steps."


async def _openrouter(prompt: str, api_key: str) -> str:
    if not OPENROUTER_MODEL.endswith(":free"):
        raise ValueError(f"OPENROUTER_MODEL must be a free model id ending in ':free', got {OPENROUTER_MODEL!r}")
    payload = {"model": OPENROUTER_MODEL, "messages": [{"role": "user", "content": prompt}]}
    async with httpx.AsyncClient(timeout=45) as client:
        response = await client.post(OPENROUTER_URL, json=payload, headers={"Authorization": f"Bearer {api_key}"})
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
            record_event("ai_provider_error", level="warning", provider=provider, attempt=attempt, error=type(exc).__name__)
            if attempt < MAX_ATTEMPTS:
                await asyncio.sleep(0.75 * attempt)
    raise last_exc  # type: ignore[misc]
