import asyncio
import logging
import os
import random
from typing import Any

import httpx

from .runtime import APP_NAME, record_event


OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "google/gemini-2.0-flash-001")
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
MAX_ATTEMPTS = int(os.getenv("AI_MAX_ATTEMPTS", "2"))
RETRY_STATUS = {408, 409, 425, 429, 500, 502, 503, 504}
MAX_RETRY_AFTER_SECONDS = 5.0
logger = logging.getLogger(APP_NAME)
_client: httpx.AsyncClient | None = None


def _http() -> httpx.AsyncClient:
    # One pooled client for the process: keep-alive and TLS sessions are reused across calls.
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(timeout=httpx.Timeout(45, connect=5), limits=httpx.Limits(max_connections=20, max_keepalive_connections=10))
    return _client


async def close_client() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


def _retryable(exc: Exception) -> bool:
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in RETRY_STATUS
    return isinstance(exc, (httpx.TimeoutException, httpx.TransportError))


def _delay(exc: Exception, attempt: int) -> float:
    # Honour the provider's Retry-After when it sends one (capped); otherwise back off with jitter.
    if isinstance(exc, httpx.HTTPStatusError):
        try:
            return min(MAX_RETRY_AFTER_SECONDS, float(exc.response.headers.get("retry-after", "")))
        except ValueError:
            pass
    return 0.5 * 2 ** (attempt - 1) * (0.5 + random.random())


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
    response = await _http().post(OPENROUTER_URL, json=payload, headers=headers)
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
            retry = attempt < MAX_ATTEMPTS and _retryable(exc)
            record_event("ai_provider_error", level="warning", provider=provider, attempt=attempt, error=str(exc), retry=retry)
            if not retry:
                break  # a 400 or 401 will fail the same way again
            await asyncio.sleep(_delay(exc, attempt))
    raise last_exc  # type: ignore[misc]
