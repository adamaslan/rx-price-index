import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.summary_guard import SummaryCache, invented_numbers  # noqa: E402


def test_numbers_must_come_from_the_prompt() -> None:
    prompt = "Nearby: [{'price': 14.5, 'miles': 0.1}, {'price': 1250.0}] atorvastatin 20 mg"
    assert invented_numbers("Pharmacy A lists it at $14.50, 0.1 miles away; the visit is $1,250.", prompt) == []
    assert invented_numbers("Two options: $14.50 and 20 mg.", prompt) == []
    assert invented_numbers("It costs $3.99.", prompt) == [3.99]


def test_cache_expires_and_evicts() -> None:
    c = SummaryCache(max_items=2, ttl_seconds=60)
    c.put("a", "1"); c.put("b", "2"); c.put("c", "3")
    assert c.get("a") is None and c.get("c") == "3"
    c.ttl = -1
    assert c.get("c") is None
