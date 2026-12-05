"""Engine and API tests. No AI key is set, so the stub model answers unless a test fakes the AI."""

import asyncio
import json
import os

from fastapi.testclient import TestClient

from app import engine
from app.engine import Workflow, in_scope, intake_stub, load_places, match_pharmacy, parse_request, rank
from app.main import app

os.environ.pop("OPENROUTER_API_KEY", None)

client = TestClient(app)


def names(places) -> list[str]:
    return [p.name for p in places]


def fire(**body) -> dict:
    wf = client.post("/api/workflows", json=body).json()
    return client.post(f"/api/workflows/{wf['id']}/fire").json()


def status(result: dict) -> str:
    return next(r["status"] for r in client.get("/api/runs").json()["runs"] if r["id"] == result["run_id"])


def test_rank_insurance_filter_and_pharmacy_pairing() -> None:
    wf = Workflow(item="atorvastatin 20 mg", max_price=15)
    # C is 3.3 mi away but $8 cheaper than the pharmacy next door. D is over $15; E is outside the radius.
    assert names(rank(wf, in_scope(wf, load_places()))) == ["Sample Pharmacy C", "Sample Pharmacy B", "Sample Pharmacy A"]
    found = in_scope(Workflow(insurance="Sample Plan C", max_price=300), load_places())
    assert sorted(names(found)) == ["Dr. Sample Rivera", "Sample Health Center", "Sample Rural Clinic"]
    wf = Workflow(item="urgent care visit", insurance="Sample Plan B", max_price=200)
    top = rank(wf, in_scope(wf, load_places()))
    pairs = match_pharmacy(wf, top, load_places())
    assert (pairs[0]["place"], pairs[0]["pharmacy"], pairs[0]["shared_plans"]) == ("Sample Urgent Care South", "Sample Pharmacy C", ["Sample Plan B"])
    assert all(p["pharmacy"] != "Sample Pharmacy B" for p in pairs)  # B takes only Plan A


def test_fire_runs_the_chain_and_saves_a_run() -> None:
    result = fire(insurance="Sample Plan C")
    assert [s["action"] for s in result["steps"]] == ["trigger", "rank", "match_pharmacy", "summarize"]
    assert [t["name"] for t in result["top"]] == ["Sample Health Center", "Dr. Sample Rivera"]
    assert result["steps"][3]["detail"] == "summary from stub model (no AI key set)"
    assert "Sample Pharmacy C shares Sample Plan C" in result["summary"]
    assert status(result) == "completed" and client.get("/api/runs").json()["runs"][0]["id"] == result["run_id"]


def test_trigger_not_met_is_skipped_and_inputs_are_normalized() -> None:
    result = fire(item="atorvastatin 20 mg", max_price=5)  # only E is under $5, and it is outside the radius
    assert result["fired"] is False and result["top"] == []
    assert status(result) == "skipped"
    assert fire(item="  Atorvastatin 20 MG ", max_price=15)["fired"] is True


def test_bad_inputs_get_422_not_500() -> None:
    assert client.post("/api/workflows", content='{"max_price": NaN}', headers={"content-type": "application/json"}).status_code == 422
    for bad in ({"max_price": -1}, {"radius_miles": 0}, {"item": " "}):
        assert client.post("/api/workflows", json=bad).status_code == 422, bad


def test_ai_timeout_falls_back_to_the_stub_summary(monkeypatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "test")
    monkeypatch.setenv("AI_TIMEOUT_SECONDS", "0.2")

    async def hang(prompt):
        await asyncio.sleep(5)

    monkeypatch.setattr(engine, "ask_ai", hang)
    result = fire(insurance="Sample Plan C")
    assert result["steps"][3]["detail"] == "summary from stub model (AI timed out)"
    assert result["summary"].startswith("Sample Health Center is the lowest total")


def test_bad_price_data_fails_the_run_instead_of_crashing(tmp_path, monkeypatch) -> None:
    rows = json.loads(engine.PLACES_FILE.read_text())
    bad = tmp_path / "places.json"
    bad.write_text(json.dumps(rows + [{"name": "broken"}, {**rows[0], "price": -1}]))
    monkeypatch.setattr(engine, "PLACES_FILE", bad)
    assert len(load_places()) == len(rows)  # bad rows are skipped, the rest load
    bad.write_text("{not json")
    assert client.post("/api/workflows/intake", json={"text": "x"}).status_code == 503
    result = fire()
    assert status(result) == "failed"


def test_intake_stub_and_endpoint() -> None:
    fields = intake_stub("a primary care visit under $80 within 5 miles, I have Sample Plan B", load_places())
    assert fields == {"item": "primary care visit", "insurance": "Sample Plan B", "max_price": 80.0, "radius_miles": 5.0}
    assert intake_stub("something for my knee", load_places()) == {}
    body = client.post("/api/workflows/intake", json={"text": "urgent care visit under 100 dollars, Sample Plan A"}).json()
    assert body["source"] == "stub" and body["workflow"]["max_price"] == 100.0
    assert "no AI key set" in body["note"] and "radius_miles" in body["note"]
    assert client.post("/api/workflows/intake", json={"text": "visit within 0 miles"}).status_code == 422
    assert client.post("/api/workflows/intake", json={"text": ""}).status_code == 422


def test_ai_intake_reply_is_validated(monkeypatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "test")
    for reply, source in (
        ('```json\n{"item": "chest x-ray", "max_price": 200}\n```', "ai"),
        ('{"item": "chest x-ray", "max_price": -5}', "stub"),
        ("Sure! Here you go.", "stub"),
    ):
        monkeypatch.setattr(engine, "ask_ai", lambda prompt, r=reply: asyncio.sleep(0, r))
        assert asyncio.run(parse_request("chest x-ray", load_places()))["source"] == source, reply
