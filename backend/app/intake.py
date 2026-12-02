"""Turn a free-text request into workflow fields.

With an AI key, the model is asked for JSON and the reply is validated against the
Workflow model. With no key, or on any AI failure or invalid reply, the stub model
does the job, and the response says which one answered.
"""

import asyncio
import json
import os
import re
from typing import get_args

from .ai_providers import ai_configured, generate_text
from .models import Kind, Place, Workflow
from .runtime import record_event
from .stub_model import intake_stub

FIELDS = ("item", "kind", "insurance", "max_price", "radius_miles")
AI_TIMEOUT_SECONDS = float(os.getenv("AI_INTAKE_TIMEOUT_SECONDS", "20"))


def build_prompt(text: str, places: list[Place]) -> str:
    items = sorted({p.item for p in places})
    plans = sorted({a for p in places for a in p.accepts})
    kinds = list(get_args(Kind))
    return (
        "Turn the request below into one JSON object with keys "
        f"{', '.join(FIELDS)}. item must be one of {items}. "
        f"kind must be one of {kinds} or an empty string. "
        f"insurance must be one of {plans} or an empty string. "
        "max_price and radius_miles are numbers. Reply with JSON only.\n"
        f"Request: {text}"
    )


def parse_ai_reply(raw: str) -> dict:
    body = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip())
    data = json.loads(body)
    if not isinstance(data, dict):
        raise ValueError("reply is not a JSON object")
    fields = {k: data[k] for k in FIELDS if k in data}
    Workflow(**fields)  # raises if the reply breaks the workflow rules
    return fields


async def parse_request(text: str, places: list[Place]) -> dict:
    """Returns {"fields": {...}, "source": "ai" | "stub", "note": "..."}."""
    if not ai_configured():
        return _stub(text, places, "no AI key set")
    try:
        raw = await asyncio.wait_for(generate_text(build_prompt(text, places), purpose="workflow intake"), AI_TIMEOUT_SECONDS)
        return {"fields": parse_ai_reply(raw), "source": "ai", "note": "parsed by AI"}
    except Exception as exc:
        reason = "timed out" if isinstance(exc, asyncio.TimeoutError) else exc.__class__.__name__
        record_event("ai_intake_fallback", level="warning", reason=reason)
        return _stub(text, places, f"AI {reason}")


def _stub(text: str, places: list[Place], why: str) -> dict:
    fields = intake_stub(text, places)
    missing = [f for f in FIELDS if f not in fields]
    note = f"stub model used ({why})"
    if missing:
        note += f"; defaults kept for {', '.join(missing)}"
    return {"fields": fields, "source": "stub", "note": note}
