"""Care price engine. The AI steps (intake, summary) fall back to a deterministic stub with no key or on any failure."""

import asyncio
import json
import logging
import math
import os
import re
from pathlib import Path
from typing import Literal

import httpx
from pydantic import BaseModel, Field, ValidationError, field_validator

PLACES_FILE = Path(__file__).parent / "data" / "places.json"
MILE_COST = 0.40  # dollars of effort per mile; arbitrary, tune it
HOME = (40.7128, -74.0060)  # where "you" are (sample location)
AI_URL = "https://openrouter.ai/api/v1/chat/completions"
FIELDS = ("item", "insurance", "max_price", "radius_miles")  # what intake may set
PRICE_RE = re.compile(r"(?:under|below|at most|up to|max(?:imum)?|less than)\s*\$?\s*(\d+(?:\.\d+)?)")
RADIUS_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:miles?|mi)\b")
log = logging.getLogger("care-price-index")
_cache: dict = {}


def clean(text: str) -> str:
    return " ".join(text.split()).lower()


class Workflow(BaseModel):
    id: str = ""
    item: str = Field("primary care visit", min_length=1, max_length=120)
    insurance: str = Field("", max_length=120)  # a plan name; empty means everyone
    fill_drug: str = Field("atorvastatin 20 mg", min_length=1, max_length=120)
    max_price: float = Field(150.0, ge=0, le=100_000, allow_inf_nan=False)
    radius_miles: float = Field(10.0, gt=0, le=500, allow_inf_nan=False)

    @field_validator("item", "insurance", "fill_drug", mode="before")
    @classmethod
    def _tidy(cls, v):
        return " ".join(v.split()) if isinstance(v, str) else v


class Place(BaseModel):
    name: str = Field(min_length=1)
    kind: Literal["pharmacy", "doctor", "urgent_care", "hospital"]
    address: str
    lat: float = Field(ge=-90, le=90, allow_inf_nan=False)
    lon: float = Field(ge=-180, le=180, allow_inf_nan=False)
    item: str = Field(min_length=1)
    price: float = Field(ge=0, allow_inf_nan=False)
    accepts: list[str]
    source: str
    as_of: str
    miles: float = 0  # set by rank()
    score: float = 0


class PlacesUnavailable(RuntimeError): ...


def _valid(row) -> Place | None:
    try:
        return Place.model_validate(row)
    except ValidationError:
        log.warning("place row skipped: %s", str(row)[:80])
        return None


def load_places() -> list[Place]:
    # Re-read only when the file changes. A bad row is skipped, not fatal.
    try:
        key = (PLACES_FILE, PLACES_FILE.stat().st_mtime_ns)
        if key not in _cache:
            rows = json.loads(PLACES_FILE.read_text())
            if not isinstance(rows, list):
                raise TypeError("expected a list of places")
            _cache.clear()
            _cache[key] = [p for p in map(_valid, rows) if p]
        return _cache[key]
    except (OSError, ValueError, TypeError) as exc:
        raise PlacesUnavailable(f"price data unavailable: {exc.__class__.__name__}") from exc


def accepts(place: Place, plan: str) -> bool:
    return clean(plan) in {clean(a) for a in place.accepts}


def in_scope(wf: Workflow, places: list[Place]) -> list[Place]:
    return [p for p in places if clean(p.item) == clean(wf.item) and (not wf.insurance or accepts(p, wf.insurance))]


def rank(wf: Workflow, places: list[Place], max_price: float | None = None) -> list[Place]:
    limit = wf.max_price if max_price is None else max_price
    ranked = []
    for p in places:
        p1, p2 = math.radians(HOME[0]), math.radians(p.lat)  # haversine distance from HOME, in miles
        h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(p.lon - HOME[1]) / 2) ** 2
        d = 2 * 3958.8 * math.asin(min(1.0, math.sqrt(h)))
        if p.price <= limit and d <= wf.radius_miles:
            ranked.append(p.model_copy(update={"miles": round(d, 1), "score": round(p.price + MILE_COST * d, 2)}))
    return sorted(ranked, key=lambda r: (r.score, r.name))  # name breaks ties so runs repeat


def match_pharmacy(wf: Workflow, top: list[Place], places: list[Place]) -> list[dict]:
    """For each non-pharmacy result, the best nearby pharmacy that shares one of its plans."""
    pharmacies = [p for p in places if p.kind == "pharmacy" and clean(p.item) == clean(wf.fill_drug)]
    pairs = []
    for t in top:
        if t.kind == "pharmacy":
            continue
        shared = lambda ph, t=t: [a for a in t.accepts if accepts(ph, a) and (not wf.insurance or clean(a) == clean(wf.insurance))]
        for ph in rank(wf, [ph for ph in pharmacies if shared(ph)], max_price=math.inf)[:1]:  # the limit is for the visit
            pairs.append({"place": t.name, "pharmacy": ph.name, "shared_plans": shared(ph), "drug_price": ph.price, "miles": ph.miles})
    return pairs


async def ask_ai(prompt: str) -> str:
    """One OpenRouter call; raises on HTTP errors and empty replies."""
    async with httpx.AsyncClient(timeout=45) as client:
        body = {"model": os.getenv("OPENROUTER_MODEL", "google/gemini-2.0-flash-001"), "messages": [{"role": "user", "content": prompt}]}
        response = await client.post(AI_URL, json=body, headers={"Authorization": f"Bearer {os.environ['OPENROUTER_API_KEY']}"})
        response.raise_for_status()
        text = (response.json()["choices"][0]["message"]["content"] or "").strip()
    if not text:
        raise ValueError("empty reply")
    return text


async def try_ai(prompt: str) -> tuple[str | None, str]:
    """(reply, "") on success, else (None, why the stub has to answer)."""
    if not os.getenv("OPENROUTER_API_KEY"):
        return None, "no AI key set"
    try:
        return await asyncio.wait_for(ask_ai(prompt), float(os.getenv("AI_TIMEOUT_SECONDS", "20"))), ""
    except Exception as exc:
        why = "timed out" if isinstance(exc, asyncio.TimeoutError) else exc.__class__.__name__
        log.warning("AI call failed, stub used: %s", why)
        return None, f"AI {why}"


def stub_summary(wf: Workflow, top: list[Place], pairs: list[dict]) -> str:
    if not top:
        return f"Nothing within {wf.radius_miles:g} miles lists {wf.item}."
    lines = [f"{p.name} is {'the lowest total' if i == 0 else 'next'} for {wf.item} at ${p.price:.2f}, {p.miles} miles away." for i, p in enumerate(top[:2])]
    if pairs:
        lines.append(f"{pairs[0]['pharmacy']} shares {', '.join(pairs[0]['shared_plans'])} and lists {wf.fill_drug} at ${pairs[0]['drug_price']:.2f}.")
    return " ".join(lines)


async def summarize(wf: Workflow, top: list[Place], pairs: list[dict]) -> tuple[str, str]:
    reply, why = await try_ai(
        f"Write 3 plain sentences for a shopper comparing {wf.item} options. Nearby, best first: "
        f"{[p.model_dump(include={'name', 'kind', 'price', 'miles', 'accepts'}) for p in top]}. "
        f"Pharmacy pairings on a shared plan: {pairs}. State prices, distances and plans only. No medical advice."
    )
    if reply:
        return reply[:1200], "summary written by AI"
    return stub_summary(wf, top, pairs), f"summary from stub model ({why})"


async def run_workflow(wf: Workflow) -> dict:
    """Trigger (a price under the limit within the radius), then rank, pair and summarize."""
    places = load_places()
    found = rank(wf, in_scope(wf, places))
    if not found:
        return {"fired": False, "steps": [{"action": "trigger", "ok": True, "detail": f"no price at or under ${wf.max_price:.2f}"}], "top": [], "pairs": [], "summary": ""}
    top = found[:3]
    pairs = match_pharmacy(wf, top, places)
    summary, note = await summarize(wf, top, pairs)
    steps = [
        ("trigger", f"a price is at or under ${wf.max_price:.2f}"),
        ("rank", f"{len(top)} within {wf.radius_miles:g} mi"),
        ("match_pharmacy", f"{len(pairs)} paired with a pharmacy on a shared plan"),
        ("summarize", note),
    ]
    return {"fired": True, "steps": [{"action": a, "ok": True, "detail": d} for a, d in steps], "top": top, "pairs": pairs, "summary": summary}


def intake_stub(text: str, places: list[Place]) -> dict:
    """Keyword match against the item names, plan names and numbers in the text."""
    t = clean(text)
    longest = lambda options: next((o for o in sorted(set(options), key=len, reverse=True) if clean(o) in t), None)
    price, radius = PRICE_RE.search(t), RADIUS_RE.search(t)
    fields = {
        "item": longest(clean(p.item) for p in places),
        "insurance": longest(a for p in places for a in p.accepts),
        "max_price": price and float(price.group(1)),
        "radius_miles": radius and float(radius.group(1)),
    }
    return {k: v for k, v in fields.items() if v is not None}


def parse_ai_reply(raw: str) -> dict:
    data = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip()))
    fields = {k: data[k] for k in FIELDS if k in data}  # TypeError if not an object
    Workflow(**fields)  # raises if the reply breaks the workflow rules
    return fields


async def parse_request(text: str, places: list[Place]) -> dict:
    """Free text to workflow fields: {"fields", "source": "ai" | "stub", "note"}."""
    items, plans = sorted({p.item for p in places}), sorted({a for p in places for a in p.accepts})
    reply, why = await try_ai(
        f"Turn the request below into one JSON object with keys {', '.join(FIELDS)}. item must be one of {items}. "
        f"insurance must be one of {plans} or an empty string. "
        f"max_price and radius_miles are numbers. Reply with JSON only.\nRequest: {text}"
    )
    if reply:
        try:
            return {"fields": parse_ai_reply(reply), "source": "ai", "note": "parsed by AI"}
        except Exception as exc:
            why = f"AI {exc.__class__.__name__}"
    fields = intake_stub(text, places)
    missing = [f for f in FIELDS if f not in fields]
    note = f"stub model used ({why})" + (f"; defaults kept for {', '.join(missing)}" if missing else "")
    return {"fields": fields, "source": "stub", "note": note}
