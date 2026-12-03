"""Stub model, used when no AI key is set.

It stands in for the real providers with the same two jobs: write the run summary,
and turn a free-text request into workflow fields. It makes no network call and is
deterministic, so tests and the demo repeat. Its output is labelled as stub output.
"""

import re

from .models import Kind, Pair, Place, RankedPlace, Workflow, clean

KIND_WORDS: tuple[tuple[str, Kind], ...] = (
    ("urgent care", "urgent_care"),
    ("hospital", "hospital"),
    ("pharmacy", "pharmacy"),
    ("doctor", "doctor"),
)
# A number followed by a distance unit is a radius, never a price: "under 10 miles" must not set max_price=10.
PRICE_RE = re.compile(r"(?:under|below|at most|up to|max(?:imum)?|less than)\s*\$?\s*(\d+(?:\.\d+)?)(?![\d.]|\s*(?:miles?|mi)\b)")
RADIUS_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:miles?|mi)\b")


def summary_stub(wf: Workflow, top: list[RankedPlace], pairs: list[Pair]) -> str:
    if not top:
        return f"Nothing within {wf.radius_miles:g} miles lists {wf.item}."
    best = top[0]
    first = f"{best.name} is the lowest total for {wf.item} at ${best.price:.2f}, {best.miles} miles away."
    second = (
        f"{top[1].name} follows at ${top[1].price:.2f}, {top[1].miles} miles away."
        if len(top) > 1
        else "No other place within range lists it."
    )
    third = (
        f"{pairs[0].pharmacy} shares {', '.join(pairs[0].shared_plans)} and lists {wf.fill_drug} at ${pairs[0].drug_price:.2f}."
        if pairs
        else "No pharmacy on a shared plan was found."
    )
    return f"{first} {second} {third}"


def intake_stub(text: str, places: list[Place]) -> dict:
    """Keyword match against the item names, kinds, plan names and numbers in the text."""
    lowered = clean(text)
    fields: dict = {}
    items = sorted({clean(p.item) for p in places}, key=len, reverse=True)
    item = next((i for i in items if i and i in lowered), None)
    if item:
        fields["item"] = item
    kind = next((k for word, k in KIND_WORDS if word in lowered), None)
    if kind:
        fields["kind"] = kind
    plans = sorted({a for p in places for a in p.accepts}, key=len, reverse=True)
    plan = next((a for a in plans if clean(a) in lowered), None)
    if plan:
        fields["insurance"] = plan
    if match := PRICE_RE.search(lowered):
        fields["max_price"] = float(match.group(1))
    if match := RADIUS_RE.search(lowered):
        fields["radius_miles"] = float(match.group(1))
    return fields
