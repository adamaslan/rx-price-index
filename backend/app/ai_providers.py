import asyncio
import logging
import os
from typing import Any

import httpx

from .runtime import APP_NAME, record_event


OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "google/gemini-2.0-flash-001")
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
MAX_ATTEMPTS = int(os.getenv("AI_MAX_ATTEMPTS", "2"))
logger = logging.getLogger(APP_NAME)


def provider_status() -> dict[str, Any]:
    return {
        "openrouter_configured": bool(os.getenv("OPENROUTER_API_KEY")),
        "openrouter_model": OPENROUTER_MODEL,
        "max_attempts": MAX_ATTEMPTS,
    }


def ai_configured() -> bool:
    return bool(os.getenv("OPENROUTER_API_KEY"))


async def generate_text(prompt: str, *, purpose: str) -> str:
    # Callers check ai_configured() first and use the stub model otherwise.
    api_key = os.getenv("OPENROUTER_API_KEY")
    if not api_key:
        raise RuntimeError(f"OPENROUTER_API_KEY is not set; no AI provider for {purpose}")
    return await _with_retries(lambda: _openrouter(prompt, api_key), "openrouter")


async def _openrouter(prompt: str, api_key: str) -> str:
    payload = {"model": OPENROUTER_MODEL, "messages": [{"role": "user", "content": prompt}]}
    headers = {"Authorization": f"Bearer {api_key}", "X-Title": APP_NAME}
    async with httpx.AsyncClient(timeout=45) as client:
        response = await client.post(OPENROUTER_URL, json=payload, headers=headers)
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
        if not content:
            raise RuntimeError("OpenRouter returned an empty completion")
        return content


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
