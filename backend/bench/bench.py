"""Benchmark and behaviour probe, run unchanged on the 100% and 80% branches.

    cd backend && python -m bench.bench            # prints JSON
    cd backend && python -m bench.bench --rows 20000

It never calls a real AI provider: httpx is swapped for a MockTransport and every
outbound request is counted. Synthetic places are written to a temp file, so the
sample data in app/data is never touched.
"""

import argparse
import asyncio
import json
import os
import random
import statistics
import sys
import tempfile
import time
import tracemalloc
from pathlib import Path

os.environ.pop("OPENROUTER_API_KEY", None)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402

REAL_ASYNC_CLIENT = httpx.AsyncClient
os.environ.setdefault("LOG_LEVEL", "ERROR")

ITEMS = ["primary care visit", "urgent care visit", "chest x-ray", "atorvastatin 20 mg"]
PLANS = ["Sample Plan A", "Sample Plan B", "Sample Plan C"]
KIND_FOR = {"primary care visit": "doctor", "urgent care visit": "urgent_care", "chest x-ray": "hospital", "atorvastatin 20 mg": "pharmacy"}


def synthetic_places(n: int) -> list[dict]:
    rnd = random.Random(42)
    rows = []
    for i in range(n):
        item = ITEMS[i % len(ITEMS)]
        rows.append({
            "name": f"Synthetic {i}", "kind": KIND_FOR[item], "address": f"{i} Bench St",
            # spread across roughly a 300 x 300 mile box around NYC, so most rows sit outside a 10 mile radius
            "lat": 40.7128 + rnd.uniform(-2.2, 2.2), "lon": -74.006 + rnd.uniform(-2.9, 2.9),
            "item": item, "price": round(rnd.uniform(3, 400), 2),
            "accepts": rnd.sample(PLANS, rnd.randint(0, 3)), "source": "synthetic", "as_of": "2026-12-01",
        })
    return rows


def timed(fn, repeat: int) -> dict:
    samples = []
    for _ in range(repeat):
        t = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - t) * 1000)
    samples.sort()
    return {"p50_ms": round(statistics.median(samples), 3), "p95_ms": round(samples[int(len(samples) * 0.95) - 1], 3)}


class Counter:
    clients = 0
    requests = 0


def install_mock_http(handler) -> None:
    class Counting(REAL_ASYNC_CLIENT):  # type: ignore[misc, valid-type]
        def __init__(self, *a, **kw):
            Counter.clients += 1
            kw["transport"] = httpx.MockTransport(handler)
            super().__init__(*a, **kw)

    httpx.AsyncClient = Counting  # the app looks the class up at call time


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rows", type=int, default=20000)
    ap.add_argument("--repeat", type=int, default=40)
    args = ap.parse_args()
    out: dict = {"rows": args.rows}

    tmp = Path(tempfile.mkdtemp()) / "places.json"
    tmp.write_text(json.dumps(synthetic_places(args.rows)))

    from app import engine, runtime, ai_providers, intake, stub_model  # noqa: E402
    from app.models import Workflow  # noqa: E402

    engine.PLACES = tmp
    engine._cache.clear()

    # 1. data load
    t = time.perf_counter(); places = engine.load_places(); out["load_cold_ms"] = round((time.perf_counter() - t) * 1000, 1)
    out["load_warm"] = timed(engine.load_places, args.repeat)

    # 2. ranking + 3. pairing + whole fire, no AI key (stub summary)
    wf = Workflow(item="urgent care visit", max_price=400, radius_miles=25)

    def scope_and_rank():
        found = engine.in_scope(wf, engine.load_places())
        return engine.rank(wf, found)[:3]

    out["scope_and_rank"] = timed(scope_and_rank, args.repeat)
    top = scope_and_rank()
    out["match_pharmacy"] = timed(lambda: engine.match_pharmacy(wf, top, places), args.repeat)
    out["fire_end_to_end"] = timed(lambda: asyncio.run(engine.run_workflow(wf)), args.repeat)

    # 4. provider layer: connection reuse and retry policy
    def ok_handler(request):
        Counter.requests += 1
        return httpx.Response(200, json={"choices": [{"message": {"content": "fine"}}]})

    install_mock_http(ok_handler)
    os.environ["OPENROUTER_API_KEY"] = "bench-not-a-key"
    Counter.clients = Counter.requests = 0

    async def twenty():
        for _ in range(20):
            await ai_providers.generate_text("hi", purpose="bench")

    asyncio.run(twenty())
    out["provider_clients_for_20_calls"] = Counter.clients

    def unauthorized(request):
        Counter.requests += 1
        return httpx.Response(401, json={"error": "bad key"})

    install_mock_http(unauthorized)
    if hasattr(ai_providers, "_client"):
        ai_providers._client = None  # drop the pooled client so the new transport is used
    Counter.requests = 0
    try:
        asyncio.run(ai_providers.generate_text("hi", purpose="bench"))
    except Exception:
        pass
    out["provider_requests_on_401"] = Counter.requests

    # 5. AI summary: repeat calls, prompt size, and a reply with an invented price
    engine.PLACES = Path(engine.__file__).parent / "data" / "places.json"
    engine._cache.clear()
    small = engine.load_places()
    swf = Workflow(insurance="Sample Plan C")
    stop = engine.rank(swf, engine.in_scope(swf, small))[:3]
    spairs = engine.match_pharmacy(swf, stop, small)
    calls = {"n": 0, "prompt_chars": 0}

    async def fake_ai(prompt, purpose):
        calls["n"] += 1
        calls["prompt_chars"] = len(prompt)
        return f"{stop[0].name} costs ${stop[0].price:.2f} and is {stop[0].miles} miles away."

    engine.generate_text = fake_ai
    for _ in range(10):
        asyncio.run(engine.ai_summary(swf, stop, spairs))
    out["summary_ai_calls_for_10_identical_runs"] = calls["n"]
    out["summary_prompt_chars"] = calls["prompt_chars"]

    async def invents(prompt, purpose):
        return f"{stop[0].name} costs $3.99 today."

    engine.generate_text = invents
    if hasattr(engine, "_SUMMARY_CACHE"):
        engine._SUMMARY_CACHE.clear()
    _, detail = asyncio.run(engine.ai_summary(swf, stop, spairs))
    out["summary_invented_price_accepted"] = detail == "summary written by AI"
    os.environ.pop("OPENROUTER_API_KEY", None)

    # 6. intake stub on phrases a person would type
    phrases = {
        "urgent care under 10 miles": {"item": None, "radius_miles": 10.0, "max_price": None},
        "chest x-ray under $200 within 15 miles": {"max_price": 200.0, "radius_miles": 15.0},
        "atorvastatin 20 mg up to 25 mi": {"radius_miles": 25.0, "max_price": None},
    }
    right = 0
    for text, want in phrases.items():
        got = stub_model.intake_stub(text, small)
        right += all(got.get(k) == v for k, v in want.items())
    out["intake_phrases_parsed_right"] = f"{right}/{len(phrases)}"

    # 7. run store growth
    runtime.RUNS.clear()
    tracemalloc.start()
    for i in range(10000):
        r = runtime.start_run("bench", {"i": i})
        runtime.finish_run(r["id"], "completed", "ok")
    out["runs_kept_after_10k"] = len(runtime.RUNS)
    out["run_store_kib"] = round(tracemalloc.get_traced_memory()[0] / 1024)
    tracemalloc.stop()
    out["list_runs_at_10k"] = timed(lambda: runtime.list_runs(25), args.repeat)

    # 8. API surface
    from fastapi.testclient import TestClient  # noqa: E402
    from app.main import app  # noqa: E402

    c = TestClient(app)
    out["debug_status_without_token"] = c.get("/debug").status_code
    pre = c.options("/api/runs", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"})
    out["cors_evil_origin_allowed"] = pre.headers.get("access-control-allow-origin") in ("*", "https://evil.example")
    out["nosniff_header"] = c.get("/health").headers.get("x-content-type-options") == "nosniff"

    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
