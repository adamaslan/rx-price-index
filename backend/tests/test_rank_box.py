"""The bounding-box pre-check must never drop a place the full distance check would keep."""

import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.engine import MILE_COST, miles_between, rank  # noqa: E402
from app.models import Place, Workflow  # noqa: E402


def test_box_prefilter_matches_brute_force_everywhere() -> None:
    rnd = random.Random(7)
    for home_lat, home_lon in ((40.7, -74.0), (64.8, -147.7), (-33.9, 151.2), (0.0, 179.9), (78.2, 15.6)):
        places = [
            Place(name=f"p{i}", kind="doctor", address="x", lat=max(-90, min(90, home_lat + rnd.uniform(-3, 3))),
                  lon=((home_lon + rnd.uniform(-8, 8) + 180) % 360) - 180, item="v", price=rnd.uniform(0, 50),
                  accepts=[], source="t", as_of="t")
            for i in range(800)
        ]
        wf = Workflow(item="v", lat=home_lat, lon=home_lon, radius_miles=60, max_price=40)
        brute = sorted(
            (round(p.price + MILE_COST * d, 2), p.name)
            for p in places
            if p.price <= wf.max_price and (d := miles_between(wf.lat, wf.lon, p.lat, p.lon)) <= wf.radius_miles
        )
        assert [(r.score, r.name) for r in rank(wf, places)] == brute
        assert [(r.score, r.name) for r in rank(wf, places, limit=3)] == brute[:3]
