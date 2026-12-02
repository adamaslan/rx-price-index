import os
import time
import uuid
from datetime import datetime, timezone
import logging
from typing import Any


APP_NAME = "ops-health-autopilot"
STARTED_AT = time.time()
RUNS: dict[str, dict[str, Any]] = {}
EVENTS: list[dict[str, Any]] = []
MAX_EVENTS = int(os.getenv("MAX_DEBUG_EVENTS", "200"))
logger = logging.getLogger(APP_NAME)


def allowed_origins() -> list[str]:
    raw = os.getenv("ALLOWED_ORIGINS", "*")
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def start_run(kind: str, payload: dict[str, Any]) -> dict[str, Any]:
    run_id = str(uuid.uuid4())
    record = {
        "id": run_id,
        "app": APP_NAME,
        "kind": kind,
        "status": "running",
        "created_at": now_iso(),
        "updated_at": now_iso(),
        "input_preview": str(payload)[:500],
        "summary": "",
        "error": "",
    }
    RUNS[run_id] = record
    record_event("agent_run_started", run_id=run_id, kind=kind)
    return record


def finish_run(run_id: str, status: str, summary: str, error: str = "") -> dict[str, Any]:
    record = RUNS[run_id]
    record.update({
        "status": status,
        "summary": summary[:500],
        "error": error[:500],
        "updated_at": now_iso(),
    })
    record_event("agent_run_finished", level="error" if status == "failed" else "info", run_id=run_id, kind=record["kind"], status=status, error=error)
    return record


def list_runs(limit: int = 25) -> list[dict[str, Any]]:
    return sorted(RUNS.values(), key=lambda run: run["created_at"], reverse=True)[:limit]


def get_run(run_id: str) -> dict[str, Any] | None:
    return RUNS.get(run_id)


def uptime_seconds() -> int:
    return int(time.time() - STARTED_AT)


def record_event(event: str, level: str = "info", **fields: Any) -> None:
    payload = {"ts": now_iso(), "event": event, "app": APP_NAME, **fields}
    EVENTS.append(payload)
    if len(EVENTS) > MAX_EVENTS:
        del EVENTS[: len(EVENTS) - MAX_EVENTS]
    log_level = logging.ERROR if level == "error" else logging.WARNING if level == "warning" else logging.INFO
    logger.log(log_level, event, extra={key: value for key, value in payload.items() if key != "ts"})


def recent_events(limit: int = 50) -> list[dict[str, Any]]:
    return EVENTS[-limit:]


def debug_snapshot() -> dict[str, Any]:
    status_counts: dict[str, int] = {}
    for run in RUNS.values():
        status_counts[run["status"]] = status_counts.get(run["status"], 0) + 1
    return {
        "app": APP_NAME,
        "uptime_seconds": uptime_seconds(),
        "run_count": len(RUNS),
        "run_status_counts": status_counts,
        "recent_runs": list_runs(limit=10),
        "recent_events": recent_events(limit=25),
    }
