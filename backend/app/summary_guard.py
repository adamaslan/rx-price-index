"""Checks and a cache for AI-written summaries.

invented_numbers: a price summary is only useful if every number in it came from the
data. Any number in the reply that is not in the prompt (small counts aside) is
treated as made up, and the caller falls back to the plain summary.

SummaryCache: identical runs (same model, same prompt) reuse a checked reply for a
few minutes instead of paying for another call.
"""

import re
import time
from collections import OrderedDict

NUMBER = re.compile(r"(?<![\w.])\d+(?:,\d{3})*(?:\.\d+)?")
SMALL_COUNTS = {float(n) for n in range(0, 11)}


def _numbers(text: str) -> set[float]:
    return {round(float(m.replace(",", "")), 2) for m in NUMBER.findall(text)}


def invented_numbers(reply: str, prompt: str) -> list[float]:
    allowed = _numbers(prompt) | SMALL_COUNTS
    return sorted(n for n in _numbers(reply) if n not in allowed)


class SummaryCache:
    def __init__(self, max_items: int, ttl_seconds: float):
        self.max_items, self.ttl = max_items, ttl_seconds
        self._items: OrderedDict[str, tuple[float, str]] = OrderedDict()

    def get(self, key: str) -> str | None:
        item = self._items.get(key)
        if item is None or time.monotonic() - item[0] > self.ttl:
            self._items.pop(key, None)
            return None
        self._items.move_to_end(key)
        return item[1]

    def put(self, key: str, value: str) -> None:
        self._items[key] = (time.monotonic(), value)
        self._items.move_to_end(key)
        while len(self._items) > self.max_items:
            self._items.popitem(last=False)

    def clear(self) -> None:
        self._items.clear()
