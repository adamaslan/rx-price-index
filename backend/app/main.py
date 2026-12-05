"""Care Price Index API. Workflows and runs live in memory and clear on restart."""

import logging
import os
import uuid
from collections import OrderedDict
from datetime import datetime, timezone

from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, ValidationError

from .engine import PlacesUnavailable, Workflow, load_places, log, parse_request, run_workflow

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
app = FastAPI(title="Care Price Index")
app.add_middleware(CORSMiddleware, allow_origins=os.getenv("ALLOWED_ORIGINS", "*").split(","), allow_methods=["*"], allow_headers=["*"])
WORKFLOWS: OrderedDict[str, Workflow] = OrderedDict()
RUNS: OrderedDict[str, dict] = OrderedDict()
MAX_STORED = int(os.getenv("MAX_STORED", "1000"))


def remember(store: OrderedDict, key: str, value) -> None:
    store[key] = value
    while len(store) > MAX_STORED:
        store.popitem(last=False)  # oldest goes first


@app.exception_handler(RequestValidationError)
async def validation_error(_, exc: RequestValidationError) -> JSONResponse:
    # Drop the echoed input: a NaN in it cannot be serialized and would turn a 422 into a 500.
    return JSONResponse(status_code=422, content={"detail": [{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()]})


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "ai_configured": bool(os.getenv("OPENROUTER_API_KEY"))}


@app.get("/api/runs")
async def runs() -> dict:
    return {"runs": list(reversed(RUNS.values()))[:25]}


@app.post("/api/workflows")
async def create_workflow(wf: Workflow) -> Workflow:
    wf.id = uuid.uuid4().hex[:8]
    remember(WORKFLOWS, wf.id, wf)
    return wf


class IntakeRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=500)


@app.post("/api/workflows/intake")
async def intake(req: IntakeRequest) -> dict:
    """Free text in, workflow fields out. Nothing is saved; the client posts them to /api/workflows."""
    try:
        result = await parse_request(req.text, load_places())
        wf = Workflow(**result["fields"])
    except PlacesUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    except ValidationError as exc:
        raise HTTPException(422, f"could not build a valid workflow: {exc.errors()[0]['msg']}") from exc
    return {"workflow": wf.model_dump(exclude={"id"}), "source": result["source"], "note": result["note"]}


@app.post("/api/workflows/{wf_id}/fire")
async def fire(wf_id: str) -> dict:
    if wf_id not in WORKFLOWS:
        raise HTTPException(404, "Workflow not found")
    try:
        result = await run_workflow(WORKFLOWS[wf_id])
    except Exception as exc:  # bad price data or a bug: record a failed run, never a stuck one
        log.exception("workflow %s failed", wf_id)
        detail = str(exc) if isinstance(exc, PlacesUnavailable) else f"internal error: {exc.__class__.__name__}"
        result = {"fired": False, "steps": [{"action": "trigger", "ok": False, "detail": detail}], "top": [], "pairs": [], "summary": ""}
    status = "failed" if not all(s["ok"] for s in result["steps"]) else "completed" if result["fired"] else "skipped"
    run_id = uuid.uuid4().hex
    summary = result["summary"] or result["steps"][-1]["detail"]
    remember(RUNS, run_id, {"id": run_id, "status": status, "summary": summary, "created_at": datetime.now(timezone.utc).isoformat()})
    return {"run_id": run_id, **result}

