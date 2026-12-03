"""Tests for the stub model, the intake step and the AI summary path with no key."""

import asyncio
import os
import sys
from pathlib import Path

from fastapi.testclient import TestClient

os.environ.pop("OPENROUTER_API_KEY", None)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for module_name in list(sys.modules):
    if module_name == "app" or module_name.startswith("app."):
        del sys.modules[module_name]

from app import intake  # noqa: E402
from app.engine import load_places  # noqa: E402
from app.main import app  # noqa: E402
from app.stub_model import intake_stub  # noqa: E402

client = TestClient(app)
PLACES = load_places()


def test_stub_reads_item_kind_plan_price_and_radius() -> None:
    fields = intake_stub("a doctor primary care visit under $80 within 5 miles, I have Sample Plan B", PLACES)
    assert fields == {
        "item": "primary care visit",
        "kind": "doctor",
        "insurance": "Sample Plan B",
        "max_price": 80.0,
        "radius_miles": 5.0,
    }


def test_stub_returns_nothing_it_cannot_read() -> None:
    assert intake_stub("something for my knee", PLACES) == {}


def test_intake_endpoint_uses_stub_without_a_key() -> None:
    body = client.post("/api/workflows/intake", json={"text": "urgent care visit under 100 dollars, Sample Plan A"}).json()
    assert body["source"] == "stub"
    assert body["workflow"]["item"] == "urgent care visit"
    assert body["workflow"]["insurance"] == "Sample Plan A"
    assert body["workflow"]["max_price"] == 100.0
    assert "no AI key set" in body["note"]
    assert "radius_miles" in body["note"]  # said which defaults were kept


def test_intake_rejects_a_value_the_workflow_refuses() -> None:
    response = client.post("/api/workflows/intake", json={"text": "visit under 10 miles"})
    assert response.status_code == 200  # 10 is a valid radius, so this one passes
    response = client.post("/api/workflows/intake", json={"text": "visit within 0 miles"})
    assert response.status_code == 422
    assert "could not build a valid workflow" in response.json()["detail"]


def test_intake_rejects_empty_text() -> None:
    assert client.post("/api/workflows/intake", json={"text": ""}).status_code == 422


def test_ai_reply_is_validated_and_bad_replies_fall_back(monkeypatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "test")

    async def good(prompt, purpose):
        return '```json\n{"item": "chest x-ray", "kind": "hospital", "max_price": 200, "radius_miles": 20}\n```'

    async def bad_kind(prompt, purpose):
        return '{"item": "chest x-ray", "kind": "dentist"}'

    async def not_json(prompt, purpose):
        return "Sure! Here you go."

    monkeypatch.setattr(intake, "generate_text", good)
    result = asyncio.run(intake.parse_request("chest x-ray at a hospital under 200", PLACES))
    assert result["source"] == "ai" and result["fields"]["kind"] == "hospital"

    monkeypatch.setattr(intake, "generate_text", bad_kind)
    assert asyncio.run(intake.parse_request("chest x-ray", PLACES))["source"] == "stub"

    monkeypatch.setattr(intake, "generate_text", not_json)
    fallback = asyncio.run(intake.parse_request("chest x-ray", PLACES))
    assert fallback["source"] == "stub" and "AI JSONDecodeError" in fallback["note"]


def test_summary_without_a_key_comes_from_the_stub(monkeypatch) -> None:
    from app import engine

    wf = client.post("/api/workflows", json={"insurance": "Sample Plan C"}).json()
    result = client.post(f"/api/workflows/{wf['id']}/fire").json()
    assert result["steps"][3]["detail"] == "summary from stub model (no AI key set)"
    assert result["summary"].startswith("Sample Health Center is the lowest total")
    assert engine.ai_configured() is False


def test_a_distance_is_never_read_as_a_price() -> None:
    assert intake_stub("urgent care under 10 miles", PLACES) == {"kind": "urgent_care", "radius_miles": 10.0}
    assert intake_stub("atorvastatin 20 mg up to 25 mi", PLACES)["radius_miles"] == 25.0
    assert "max_price" not in intake_stub("atorvastatin 20 mg up to 25 mi", PLACES)
    assert intake_stub("chest x-ray under $200 within 15 miles", PLACES)["max_price"] == 200.0
