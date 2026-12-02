"""Contract tests for the care price workflow backend."""

import asyncio
import json
import os
import sys
from pathlib import Path

from fastapi.testclient import TestClient

os.environ.pop("GEMINI_API_KEY", None)
os.environ.pop("MISTRAL_API_KEY", None)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for module_name in list(sys.modules):
    if module_name == "app" or module_name.startswith("app."):
        del sys.modules[module_name]

from app import engine  # noqa: E402
from app.engine import in_scope, load_places, match_pharmacy, rank, run_workflow  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Workflow  # noqa: E402


client = TestClient(app)
PHARMACY = {"item": "atorvastatin 20 mg", "max_price": 15}


def names(ranked) -> list[str]:
    return [r.name for r in ranked]


def test_rank_weighs_price_and_distance_and_honors_the_limit() -> None:
    wf = Workflow(**PHARMACY)
    ranked = rank(wf, in_scope(wf, load_places()))
    # C is 3.3 mi away but $8 cheaper than the pharmacy next door, so it wins.
    # D is over the $15 limit. E is $4 but about 43 mi away, outside the radius.
    assert names(ranked) == ["Sample Pharmacy C", "Sample Pharmacy B", "Sample Pharmacy A"]


def test_insurance_filter_drops_places_that_do_not_accept_the_plan() -> None:
    wf = Workflow(insurance="Sample Plan C", max_price=300)
    found = in_scope(wf, load_places())
    assert sorted(names(found)) == ["Dr. Sample Rivera", "Sample Health Center", "Sample Rural Clinic"]
    assert "Sample Concierge MD" not in names(found)  # accepts no plan


def test_pharmacy_pairing_needs_a_shared_plan() -> None:
    wf = Workflow(item="urgent care visit", insurance="Sample Plan B", max_price=200)
    places = load_places()
    top = rank(wf, in_scope(wf, places))
    pairs = match_pharmacy(wf, top, places)
    assert names(top) == ["Sample Urgent Care South", "Sample Urgent Care North"]
    assert [(p.place, p.pharmacy, p.shared_plans) for p in pairs][0] == ("Sample Urgent Care South", "Sample Pharmacy C", ["Sample Plan B"])
    # B accepts only Plan A, so it can never pair with a Plan B provider.
    assert all(p.pharmacy != "Sample Pharmacy B" for p in pairs)


def test_places_route_filters_by_kind_and_plan() -> None:
    urgent = client.get("/api/places", params={"kind": "urgent_care"}).json()["places"]
    assert len(urgent) == 3
    plan_c = client.get("/api/places", params={"kind": "hospital", "insurance": "Sample Plan C"}).json()["places"]
    assert [p["name"] for p in plan_c] == ["Sample Community Hospital", "Sample General Hospital"]


def test_fire_runs_the_whole_chain_and_saves_a_run() -> None:
    wf = client.post("/api/workflows", json={"insurance": "Sample Plan C"}).json()
    result = client.post(f"/api/workflows/{wf['id']}/fire").json()
    assert result["fired"] is True
    assert [s["action"] for s in result["steps"]] == ["trigger", "rank", "match_pharmacy", "summarize", "notify"]
    assert [t["name"] for t in result["top"]] == ["Sample Health Center", "Dr. Sample Rivera"]
    assert result["pairs"][0]["pharmacy"] == "Sample Pharmacy C"
    assert "Sample Pharmacy C shares Sample Plan C" in result["summary"]  # the stub writes three sentences
    assert any(run["id"] == result["run_id"] for run in client.get("/api/runs").json()["runs"])


def test_trigger_needs_a_place_inside_the_radius_under_the_limit() -> None:
    # Only E is under $5, and it is outside the 10 mile radius.
    wf = client.post("/api/workflows", json={"item": "atorvastatin 20 mg", "max_price": 5}).json()
    result = client.post(f"/api/workflows/{wf['id']}/fire").json()
    assert result["fired"] is False
    assert result["top"] == [] and result["pairs"] == []
    assert client.get(f"/api/runs/{result['run_id']}").json()["status"] == "skipped"


def test_bad_action_lists_are_rejected_before_they_are_saved() -> None:
    for actions in (["match_pharmacy", "rank"], ["rank", "teleport"], ["rank", "rank"]):
        assert client.post("/api/workflows", json={"actions": actions}).status_code == 422
    # The engine still stops at a bad step if a workflow skips validation.
    wf = Workflow.model_construct(**{**Workflow().model_dump(), "actions": ["rank", "teleport", "notify"]})
    fired, steps, _, _, _ = asyncio.run(run_workflow(wf))
    assert fired and steps[-1] == {"action": "teleport", "ok": False, "detail": "unknown action: teleport"}


def test_bad_inputs_get_422_not_500() -> None:
    raw = {"content-type": "application/json"}
    assert client.post("/api/workflows", content='{"max_price": NaN}', headers=raw).status_code == 422
    for bad in ({"max_price": -1}, {"radius_miles": 0}, {"lat": 91}, {"kind": "spa"}, {"item": " "}):
        assert client.post("/api/workflows", json=bad).status_code == 422, bad


def test_inputs_are_normalized() -> None:
    wf = client.post("/api/workflows", json={"item": "  Atorvastatin 20 MG ", "kind": "Pharmacy", "max_price": 15}).json()
    assert client.post(f"/api/workflows/{wf['id']}/fire").json()["fired"] is True


def test_ai_failure_falls_back_to_the_plain_summary(monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    monkeypatch.setenv("AI_SUMMARY_TIMEOUT_SECONDS", "0.2")

    async def hang(*args, **kwargs):
        await asyncio.sleep(5)

    monkeypatch.setattr(engine, "generate_text", hang)
    wf = client.post("/api/workflows", json={"insurance": "Sample Plan C"}).json()
    result = client.post(f"/api/workflows/{wf['id']}/fire").json()
    assert result["steps"][3] == {"action": "summarize", "ok": True, "detail": "summary written without AI (AI timed out)"}
    assert result["summary"].startswith("Best total") and result["steps"][-1]["action"] == "notify"


def test_bad_price_data_fails_the_run_instead_of_crashing(tmp_path, monkeypatch) -> None:
    rows = json.loads(engine.PLACES.read_text())
    good = tmp_path / "places.json"
    good.write_text(json.dumps(rows + [{"name": "broken"}, {**rows[0], "name": "Negative", "price": -1}]))
    monkeypatch.setattr(engine, "PLACES", good)
    assert len(load_places()) == len(rows)  # bad rows are skipped, the rest still load

    good.write_text("{not json")
    assert client.get("/api/places").status_code == 503
    wf = client.post("/api/workflows", json={}).json()
    result = client.post(f"/api/workflows/{wf['id']}/fire")
    assert result.status_code == 200
    assert client.get(f"/api/runs/{result.json()['run_id']}").json()["status"] == "failed"
