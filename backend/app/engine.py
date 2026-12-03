import asyncio
import heapq
import json
import math
import os
from pathlib import Path

from pydantic import ValidationError

from .ai_providers import ai_configured, generate_text
from .models import Pair, Place, RankedPlace, Workflow, clean
from .runtime import record_event
from .stub_model import summary_stub
from .summary_guard import SummaryCache, invented_numbers

PLACES = Path(__file__).parent / "data" / "places.json"
MILE_COST = 0.40  # dollars of effort per mile; arbitrary, tune it
SUMMARY_MAX_CHARS = 1200
_SUMMARY_CACHE = SummaryCache(max_items=256, ttl_seconds=600)
_cache: dict[tuple, list[Place]] = {}
_by_item: list = [None, {}]  # [the places list it was built from, places grouped by cleaned item]


class PlacesUnavailable(RuntimeError):
    """The price file is missing or is not a JSON list."""


def miles_between(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 3958.8 * math.asin(min(1.0, math.sqrt(h)))


def load_places() -> list[Place]:
    # Re-read only when the file changes. A bad row is skipped and logged, not fatal.
    try:
        stat = PLACES.stat()
        key = (str(PLACES), stat.st_mtime_ns, stat.st_size)
        if key in _cache:
            return _cache[key]
        rows = json.loads(PLACES.read_text())
    except (OSError, ValueError) as exc:
        raise PlacesUnavailable(f"price data unavailable: {exc.__class__.__name__}") from exc
    if not isinstance(rows, list):
        raise PlacesUnavailable("price data unavailable: expected a list of places")
    places, seen = [], set()
    for i, row in enumerate(rows):
        try:
            place = Place.model_validate(row)
        except ValidationError as exc:
            record_event("place_row_skipped", level="warning", row=i, errors=exc.error_count())
            continue
        if (place.name, clean(place.item)) in seen:
            record_event("place_row_skipped", level="warning", row=i, errors=0, reason="duplicate")
            continue
        seen.add((place.name, clean(place.item)))
        places.append(place)
    _cache.clear()
    _cache[key] = places
    return places


def _item_index(places: list[Place]) -> dict[str, list[Place]]:
    # Built once per loaded file, so a fire looks up its item instead of scanning every row.
    if _by_item[0] is not places:  # holds a reference, so the identity check cannot be fooled by id reuse
        index: dict[str, list[Place]] = {}
        for p in places:
            index.setdefault(clean(p.item), []).append(p)
        _by_item[:] = [places, index]
    return _by_item[1]


def in_scope(wf: Workflow, places: list[Place]) -> list[Place]:
    found = list(_item_index(places).get(clean(wf.item), ()))
    if wf.kind:
        found = [p for p in found if p.kind == wf.kind]
    if wf.insurance:
        found = [p for p in found if clean(wf.insurance) in (clean(a) for a in p.accepts)]
    return found


MILES_PER_DEGREE = 3958.8 * math.pi / 180


def _box(lat: float, radius: float) -> tuple[float, float]:
    # Degrees of latitude and longitude that can hold a point within radius. It is a cheap
    # pre-check, so it errs wide: longitude uses the box edge nearest a pole, plus 1%.
    dlat = radius / MILES_PER_DEGREE * 1.01
    edge = math.cos(math.radians(min(90.0, abs(lat) + dlat)))
    return dlat, (360.0 if edge < 1e-6 else dlat / edge)


def rank(wf: Workflow, found: list[Place], limit: int | None = None) -> list[RankedPlace]:
    dlat, dlon = _box(wf.lat, wf.radius_miles)
    hits = []
    for p in found:
        if p.price > wf.max_price or abs(p.lat - wf.lat) > dlat:
            continue
        lon_gap = abs(p.lon - wf.lon)
        if min(lon_gap, 360 - lon_gap) > dlon:
            continue
        d = miles_between(wf.lat, wf.lon, p.lat, p.lon)
        if d > wf.radius_miles:
            continue
        hits.append((round(p.price + MILE_COST * d, 2), p.name, d, p))
    key = lambda h: (h[0], h[1])  # name breaks ties so runs repeat
    chosen = sorted(hits, key=key) if limit is None else heapq.nsmallest(limit, hits, key=key)
    # Models are built only for the places that are returned.
    return [RankedPlace(**p.model_dump(), miles=round(d, 1), score=score) for score, _, d, p in chosen]


def trigger_met(wf: Workflow, found: list[Place]) -> bool:
    return bool(rank(wf, found, limit=1))


def match_pharmacy(wf: Workflow, top: list[RankedPlace], places: list[Place]) -> list[Pair]:
    drug, want = clean(wf.fill_drug), clean(wf.insurance)
    pharmacies = [p for p in places if p.kind == "pharmacy" and clean(p.item) == drug]
    # Rank the pharmacies once (the price limit is for the visit, not the drug), then each
    # visit place takes the first one that shares a plan with it.
    ranked = rank(wf.model_copy(update={"max_price": float("inf")}), pharmacies)
    plans = [{clean(a) for a in ph.accepts} for ph in ranked]
    pairs = []
    for t in top:
        if t.kind == "pharmacy":
            continue
        mine = [a for a in t.accepts if not want or clean(a) == want]
        for ph, theirs in zip(ranked, plans):
            shared = [a for a in mine if clean(a) in theirs]
            if shared:
                pairs.append(Pair(place=t.name, pharmacy=ph.name, shared_plans=shared, drug_price=ph.price, miles=ph.miles))
                break
    return pairs


def plain_summary(wf: Workflow, top: list[RankedPlace], pairs: list[Pair]) -> str:
    if not top:
        return f"Nothing within {wf.radius_miles:g} miles lists {wf.item}" + (f" for {wf.insurance}." if wf.insurance else ".")
    best = top[0]
    text = f"Best total for {wf.item}: {best.name} at ${best.price:.2f}, {best.miles} mi away."
    if pairs:
        text += f" It shares {', '.join(pairs[0].shared_plans)} with {pairs[0].pharmacy}, which lists {wf.fill_drug} at ${pairs[0].drug_price:.2f}."
    return text


async def ai_summary(wf: Workflow, top: list[RankedPlace], pairs: list[Pair]) -> tuple[str, str]:
    # Any AI failure (error, timeout, blank reply) falls back to the plain summary instead of failing the run.
    if not ai_configured():
        return summary_stub(wf, top, pairs), "summary from stub model (no AI key set)"
    # Only the fields the sentences need: no coordinates, addresses or provenance (fewer tokens, less to invent from).
    facts = [{"name": r.name, "kind": r.kind, "price": r.price, "miles": r.miles, "plans": r.accepts} for r in top]
    prompt = (
        f"Write 3 plain sentences for a shopper comparing {wf.item} options. "
        f"Nearby, best first: {facts}. "
        f"Pharmacy pairings on a shared insurance plan: {[p.model_dump() for p in pairs]}. "
        "State prices, distances and plans only. Use no number that is not given here. Do not give medical advice."
    )
    cache_key = f"{os.getenv('OPENROUTER_MODEL', '')}|{prompt}"
    if (hit := _SUMMARY_CACHE.get(cache_key)) is not None:
        return hit, "summary written by AI (cached)"
    timeout = float(os.getenv("AI_SUMMARY_TIMEOUT_SECONDS", "20"))
    try:
        text = (await asyncio.wait_for(generate_text(prompt, purpose="care price summary"), timeout)).strip()
    except Exception as exc:
        reason = "timed out" if isinstance(exc, asyncio.TimeoutError) else exc.__class__.__name__
        record_event("ai_summary_fallback", level="warning", reason=reason)
        return plain_summary(wf, top, pairs), f"summary written without AI (AI {reason})"
    if not text:
        record_event("ai_summary_fallback", level="warning", reason="empty reply")
        return plain_summary(wf, top, pairs), "summary written without AI (AI reply was empty)"
    if bad := invented_numbers(text, prompt):
        record_event("ai_summary_fallback", level="warning", reason="ungrounded number", numbers=bad[:5])
        return plain_summary(wf, top, pairs), "summary written without AI (AI stated a number not in the data)"
    if len(text) > SUMMARY_MAX_CHARS:
        text = text[:SUMMARY_MAX_CHARS - 1].rsplit(" ", 1)[0] + "…"
    _SUMMARY_CACHE.put(cache_key, text)  # only checked replies are cached
    return text, "summary written by AI"


async def run_workflow(wf: Workflow) -> tuple[bool, list[dict], list[RankedPlace], list[Pair], str]:
    try:
        places = load_places()
    except PlacesUnavailable as exc:
        return False, [{"action": "trigger", "ok": False, "detail": str(exc)}], [], [], ""
    found = in_scope(wf, places)
    best = rank(wf, found, limit=3)  # one pass serves both the trigger and the rank step
    if not best:
        return False, [{"action": "trigger", "ok": True, "detail": f"no price at or under ${wf.max_price:.2f}"}], [], [], ""
    steps: list[dict] = [{"action": "trigger", "ok": True, "detail": f"a price is at or under ${wf.max_price:.2f}"}]
    top: list[RankedPlace] = []
    pairs: list[Pair] = []
    summary = ""
    for name in wf.actions:
        try:
            if name == "rank":
                top = best
                detail = f"{len(top)} within {wf.radius_miles:g} mi"
            elif name == "match_pharmacy":
                if not top:
                    raise ValueError("match_pharmacy needs rank to run first")
                pairs = match_pharmacy(wf, top, places)
                detail = f"{len(pairs)} paired with a pharmacy on a shared plan"
            elif name == "summarize":
                summary, detail = await ai_summary(wf, top, pairs)
            elif name == "notify":
                record_event("price_alert", item=wf.item, best=top[0].name if top else None)
                detail = "alert logged"
            else:
                raise ValueError(f"unknown action: {name}")
            steps.append({"action": name, "ok": True, "detail": detail})
        except Exception as exc:
            steps.append({"action": name, "ok": False, "detail": str(exc)})
            break
    return True, steps, top, pairs, summary
