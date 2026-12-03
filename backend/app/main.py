import hmac
import uuid
from contextlib import asynccontextmanager
import logging
import os
import time
from collections import OrderedDict

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .ai_providers import close_client, generate_text, provider_status
from .logging_config import configure_logging
from pydantic import BaseModel, Field, ValidationError

from .engine import PlacesUnavailable, load_places, run_workflow
from .intake import parse_request
from .models import RunResult, Workflow, clean
from .runtime import APP_NAME, allowed_origins, debug_snapshot, finish_run, get_run, list_runs, now_iso, record_event, start_run, uptime_seconds


configure_logging(APP_NAME)
logger = logging.getLogger(APP_NAME)
app = FastAPI(title="Care Price Index")
WORKFLOWS: OrderedDict[str, Workflow] = OrderedDict()
MAX_WORKFLOWS = int(os.getenv("MAX_WORKFLOWS", "1000"))
ORIGINS = allowed_origins()
app.add_middleware(
    CORSMiddleware,
    allow_origins=ORIGINS,
    allow_credentials="*" not in ORIGINS,  # browsers reject credentials with a wildcard origin anyway
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-Request-ID"],
)
SECURITY_HEADERS = {"x-content-type-options": "nosniff", "referrer-policy": "no-referrer", "x-frame-options": "DENY"}


@app.middleware("http")
async def add_request_id(request: Request, call_next):
    request_id = request.headers.get("x-request-id", str(uuid.uuid4()))
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception as exc:
        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        record_event("request_failed", level="error", request_id=request_id, method=request.method, path=request.url.path, duration_ms=duration_ms, error=str(exc))
        logger.exception("request_failed", extra={"app": APP_NAME, "event": "request_failed", "request_id": request_id, "method": request.method, "path": request.url.path, "duration_ms": duration_ms, "error": str(exc)})
        raise
    duration_ms = round((time.perf_counter() - started) * 1000, 2)
    response.headers["x-request-id"] = request_id
    response.headers.update(SECURITY_HEADERS)
    logger.info("request_completed", extra={"app": APP_NAME, "event": "request_completed", "request_id": request_id, "method": request.method, "path": request.url.path, "status_code": response.status_code, "duration_ms": duration_ms})
    return response


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    # Drop the echoed input: a NaN or Infinity in it cannot be serialized and would turn a 422 into a 500.
    errors = [{"loc": list(e.get("loc", ())), "msg": e.get("msg", ""), "type": e.get("type", "")} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": errors})


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "app": "ops-health-autopilot"}


@app.get("/ready")
async def ready() -> dict:
    return {
        "status": "ready",
        "app": "ops-health-autopilot",
        "uptime_seconds": uptime_seconds(),
        "providers": provider_status(),
    }


@app.get("/api/runs")
async def runs() -> dict:
    return {"runs": list_runs()}


@app.get("/api/runs/{run_id}")
async def run_detail(run_id: str) -> dict:
    run = get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    return run


@app.get("/debug")
async def debug(request: Request) -> dict:
    # Off unless DEBUG_TOKEN is set; then the X-Debug-Token header must match. A miss looks like a missing route.
    token = os.getenv("DEBUG_TOKEN", "")
    if not token or not hmac.compare_digest(request.headers.get("x-debug-token", ""), token):
        raise HTTPException(status_code=404, detail="Not Found")
    return debug_snapshot()


@app.post("/api/workflows", response_model=Workflow)
async def create_workflow(wf: Workflow) -> Workflow:
    wf.id = uuid.uuid4().hex[:8]
    WORKFLOWS[wf.id] = wf
    while len(WORKFLOWS) > MAX_WORKFLOWS:
        WORKFLOWS.popitem(last=False)  # in-memory store; the oldest workflow goes first
    return wf


@app.get("/api/workflows")
async def workflows() -> dict:
    return {"workflows": list(WORKFLOWS.values())}


class IntakeRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=500)


@app.post("/api/workflows/intake")
async def intake_workflow(req: IntakeRequest) -> dict:
    """Free text in, workflow fields out. Nothing is saved; the client posts the result to /api/workflows."""
    try:
        places = load_places()
    except PlacesUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    result = await parse_request(req.text, places)
    try:
        wf = Workflow(**result["fields"])
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=f"could not build a valid workflow: {exc.errors()[0]['msg']}") from exc
    return {"workflow": wf.model_dump(exclude={"id"}), "source": result["source"], "note": result["note"]}


@app.post("/api/workflows/{wf_id}/fire", response_model=RunResult)
async def fire(wf_id: str) -> RunResult:
    wf = WORKFLOWS.get(wf_id)
    if not wf:
        raise HTTPException(status_code=404, detail="Workflow not found")
    run = start_run("price_workflow", wf.model_dump())
    try:
        fired, steps, top, pairs, summary = await run_workflow(wf)
    except Exception as exc:  # never leave a run stuck in "running"
        logger.exception("workflow_crashed", extra={"app": APP_NAME, "event": "workflow_crashed", "run_id": run["id"]})
        fired, steps, top, pairs, summary = False, [{"action": "run", "ok": False, "detail": f"internal error: {exc.__class__.__name__}"}], [], [], ""
    error = next((s["detail"] for s in steps if not s["ok"]), "")
    status = "failed" if error else "completed" if fired else "skipped"
    finish_run(run["id"], status, summary or steps[-1]["detail"], error)
    return RunResult(run_id=run["id"], fired=fired, steps=steps, top=top, pairs=pairs, summary=summary)


@app.get("/api/places")
async def places(item: str = "", kind: str = "", insurance: str = "") -> dict:
    try:
        all_places = load_places()
    except PlacesUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    kind = clean(kind).replace(" ", "_")
    found = [
        p for p in all_places
        if (not item or clean(p.item) == clean(item))
        and (not kind or p.kind == kind)
        and (not insurance or clean(insurance) in (clean(a) for a in p.accepts))
    ]
    return {"places": sorted(found, key=lambda p: (p.kind, p.price, p.name))}


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    yield
    await close_client()  # release pooled AI connections on shutdown


app.router.lifespan_context = _lifespan
