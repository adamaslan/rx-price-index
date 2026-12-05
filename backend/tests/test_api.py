"""Tests run with no AI key, so the stub answers. From backend/: python -m pytest -q"""

import asyncio
import os
from pathlib import Path

from fastapi.testclient import TestClient

from app import main
from app.main import app

os.environ.pop("OPENROUTER_API_KEY", None)
client = TestClient(app)


def fire(**body) -> dict:
    wf = client.post("/api/workflows", json=body).json()
    return client.post(f"/api/workflows/{wf['id']}/fire").json()


def status_of(result: dict) -> str:
    return next(r["status"] for r in client.get("/api/runs").json()["runs"] if r["id"] == result["run_id"])


def test_rank_filters_and_pairing() -> None:
    rows = main.places()
    wf = main.Workflow(item="atorvastatin 20 mg", max_price=15)
    assert [p["name"] for p in main.rank(wf, main.in_scope(wf, rows))] == ["Sample Pharmacy C", "Sample Pharmacy B", "Sample Pharmacy A"]
    wf = main.Workflow(item="urgent care visit", insurance="Sample Plan B", max_price=200)
    pairs = main.pair(wf, main.rank(wf, main.in_scope(wf, rows)), rows)
    assert (pairs[0]["place"], pairs[0]["pharmacy"], pairs[0]["shared_plans"]) == ("Sample Urgent Care South", "Sample Pharmacy C", ["Sample Plan B"])
    assert all(p["pharmacy"] != "Sample Pharmacy B" for p in pairs)  # B takes only Plan A


def test_fire_runs_the_chain_and_records_the_run() -> None:
    result = fire(insurance="Sample Plan C")
    assert [s["action"] for s in result["steps"]] == ["trigger", "rank", "match_pharmacy", "summarize"]
    assert [t["name"] for t in result["top"]] == ["Sample Health Center", "Dr. Sample Rivera"]
    assert "Sample Pharmacy C shares Sample Plan C" in result["summary"]
    assert status_of(result) == "completed"


def test_unmet_trigger_is_skipped_and_input_is_normalized() -> None:
    result = fire(item="atorvastatin 20 mg", max_price=5)  # only E is under $5, and it is outside the radius
    assert result["fired"] is False and status_of(result) == "skipped"
    assert fire(item="  Atorvastatin 20 MG ", max_price=15)["fired"] is True


def test_bad_inputs_get_422_not_500() -> None:
    assert client.post("/api/workflows", content='{"max_price": NaN}', headers={"content-type": "application/json"}).status_code == 422
    for bad in ({"max_price": -1}, {"radius_miles": 0}, {"item": " "}):
        assert client.post("/api/workflows", json=bad).status_code == 422, bad


def test_bad_price_data_fails_the_run_not_the_server(monkeypatch) -> None:
    monkeypatch.setattr(main, "PLACES_FILE", Path("/nonexistent/places.json"))
    assert status_of(fire()) == "failed"
    assert client.post("/api/workflows/intake", json={"text": "visit"}).status_code == 503


def test_ai_failure_falls_back_to_the_stub(monkeypatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "test")
    monkeypatch.setattr(main, "AI_URL", "http://127.0.0.1:9/unreachable")  # refused at once, no network
    assert fire(insurance="Sample Plan C")["steps"][3]["detail"].startswith("summary from stub model (AI ")


def test_intake_stub_and_ai_reply_validation(monkeypatch) -> None:
    body = client.post("/api/workflows/intake", json={"text": "urgent care visit under 100 dollars, Sample Plan A"}).json()
    assert body["source"] == "stub" and body["workflow"]["max_price"] == 100.0 and body["workflow"]["insurance"] == "Sample Plan A"
    assert client.post("/api/workflows/intake", json={"text": "visit within 0 miles"}).status_code == 422
    replies = (('```json\n{"item": "chest x-ray", "max_price": 200}\n```', "ai"), ('{"item": "chest x-ray", "max_price": -5}', "stub"), ("Sure! Here you go.", "stub"))
    for reply, source in replies:
        async def fake(prompt, r=reply):
            return r, ""

        monkeypatch.setattr(main, "ask_ai", fake)
        assert asyncio.run(main.intake("chest x-ray"))["source"] == source, reply
