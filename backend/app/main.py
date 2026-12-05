"""Care Price Index API: one file holding the engine and the routes. Workflows and runs live in memory."""

import json
import math
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

import httpx
from fastapi import Body, FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, ValidationError, field_validator

PLACES_FILE = Path(__file__).parent / "data" / "places.json"
HOME = (40.7128, -74.0060)  # sample location
MILE_COST = 0.40  # dollars of effort per mile; arbitrary, tune it
DRUG = "atorvastatin 20 mg"
FIELDS = ("item", "insurance", "max_price", "radius_miles")
AI_URL = "https://openrouter.ai/api/v1/chat/completions"
PRICE_RE = re.compile(r"(?:under|below|at most|up to|max(?:imum)?|less than)\s*\$?\s*(\d+(?:\.\d+)?)")
RADIUS_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:miles?|mi)\b")
WORKFLOWS: dict[str, "Workflow"] = {}
RUNS: dict[str, dict] = {}

app = FastAPI(title="Care Price Index")
app.add_middleware(CORSMiddleware, allow_origins=os.getenv("ALLOWED_ORIGINS", "*").split(","), allow_methods=["*"], allow_headers=["*"])


class Workflow(BaseModel):
    item: str = Field("primary care visit", min_length=1, max_length=120)
    insurance: str = Field("", max_length=120)  # empty means any plan, or cash
    max_price: float = Field(150.0, ge=0, le=100_000, allow_inf_nan=False)
    radius_miles: float = Field(10.0, gt=0, le=500, allow_inf_nan=False)

    @field_validator("item", "insurance", mode="before")
    @classmethod
    def tidy(cls, v):
        return " ".join(v.split()) if isinstance(v, str) else v


def clean(text: str) -> str:
    return " ".join(text.split()).lower()


def step(action: str, detail: str, ok: bool = True) -> dict:
    return {"action": action, "ok": ok, "detail": detail}


def places() -> list[dict]:
    try:
        return json.loads(PLACES_FILE.read_text())
    except (OSError, ValueError) as exc:
        raise HTTPException(503, f"price data unavailable: {exc.__class__.__name__}") from exc


def plan_ok(place: dict, plan: str) -> bool:
    return clean(plan) in {clean(a) for a in place["accepts"]}


def in_scope(wf: Workflow, rows: list[dict]) -> list[dict]:
    return [p for p in rows if clean(p["item"]) == clean(wf.item) and (not wf.insurance or plan_ok(p, wf.insurance))]


def rank(wf: Workflow, rows: list[dict], limit: float | None = None) -> list[dict]:
    """Inside the radius and under the limit, lowest total (price plus travel cost) first."""
    limit = wf.max_price if limit is None else limit
    p1, ranked = math.radians(HOME[0]), []
    for p in rows:
        p2 = math.radians(p["lat"])
        h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(p["lon"] - HOME[1]) / 2) ** 2
        miles = 2 * 3958.8 * math.asin(min(1.0, math.sqrt(h)))
        if p["price"] <= limit and miles <= wf.radius_miles:
            ranked.append({**p, "miles": round(miles, 1), "total": p["price"] + MILE_COST * miles})
    return sorted(ranked, key=lambda r: (r["total"], r["name"]))


def pair(wf: Workflow, top: list[dict], rows: list[dict]) -> list[dict]:
    """For each non-pharmacy result: the closest pharmacy with the drug that shares one of its plans."""
    pharmacies = [p for p in rows if p["kind"] == "pharmacy" and clean(p["item"]) == clean(DRUG)]
    pairs = []
    for t in top:
        if t["kind"] == "pharmacy":
            continue
        shared = lambda ph, t=t: [a for a in t["accepts"] if plan_ok(ph, a) and (not wf.insurance or clean(a) == clean(wf.insurance))]
        best = rank(wf, [ph for ph in pharmacies if shared(ph)], limit=math.inf)[:1]  # the limit is for the visit
        if best:
            ph = best[0]
            pairs.append({"place": t["name"], "pharmacy": ph["name"], "shared_plans": shared(ph), "drug_price": ph["price"], "miles": ph["miles"]})
    return pairs


async def ask_ai(prompt: str) -> tuple[str | None, str]:
    """(reply, "") from OpenRouter, or (None, why the stub answers instead). Never raises."""
    key = os.getenv("OPENROUTER_API_KEY")
    if not key:
        return None, "no AI key set"
    try:
        async with httpx.AsyncClient(timeout=float(os.getenv("AI_TIMEOUT_SECONDS", "20"))) as client:
            body = {"model": os.getenv("OPENROUTER_MODEL", "google/gemini-2.0-flash-001"), "messages": [{"role": "user", "content": prompt}]}
            res = await client.post(AI_URL, json=body, headers={"Authorization": f"Bearer {key}"})
            res.raise_for_status()
            text = (res.json()["choices"][0]["message"]["content"] or "").strip()
    except Exception as exc:
        return None, f"AI {'timed out' if isinstance(exc, httpx.TimeoutException) else exc.__class__.__name__}"
    return (text, "") if text else (None, "AI reply was empty")


def stub_summary(wf: Workflow, top: list[dict], pairs: list[dict]) -> str:
    if not top:
        return f"Nothing within {wf.radius_miles:g} miles lists {wf.item}."
    lines = [f"{p['name']} is {'the lowest total' if i == 0 else 'next'} for {wf.item} at ${p['price']:.2f}, {p['miles']} miles away." for i, p in enumerate(top[:2])]
    if pairs:
        lines.append(f"{pairs[0]['pharmacy']} shares {', '.join(pairs[0]['shared_plans'])} and lists {DRUG} at ${pairs[0]['drug_price']:.2f}.")
    return " ".join(lines)


async def run(wf: Workflow) -> dict:
    """Trigger on a price under the limit within the radius, then rank, pair with a pharmacy, summarize."""
    rows = places()
    found = rank(wf, in_scope(wf, rows))
    if not found:
        return {"fired": False, "steps": [step("trigger", f"no price at or under ${wf.max_price:.2f}")], "top": [], "pairs": [], "summary": ""}
    top, pairs = found[:3], pair(wf, found[:3], rows)
    text, why = await ask_ai(
        f"Write 3 plain sentences for a shopper comparing {wf.item} options. Nearby, best first: {top}. "
        f"Pharmacy pairings on a shared plan: {pairs}. State prices, distances and plans only. No medical advice."
    )
    return {
        "fired": True,
        "steps": [
            step("trigger", f"a price is at or under ${wf.max_price:.2f}"),
            step("rank", f"{len(top)} within {wf.radius_miles:g} mi"),
            step("match_pharmacy", f"{len(pairs)} paired with a pharmacy on a shared plan"),
            step("summarize", "summary written by AI" if text else f"summary from stub model ({why})"),
        ],
        "top": top,
        "pairs": pairs,
        "summary": text[:1200] if text else stub_summary(wf, top, pairs),
    }


def stub_intake(text: str, rows: list[dict]) -> dict:
    """Keyword match against item names, plan names and numbers in the text."""
    t = clean(text)
    longest = lambda options: next((o for o in sorted(set(options), key=len, reverse=True) if clean(o) in t), None)
    price, radius = PRICE_RE.search(t), RADIUS_RE.search(t)
    fields = {
        "item": longest(p["item"] for p in rows),
        "insurance": longest(a for p in rows for a in p["accepts"]),
        "max_price": price and float(price.group(1)),
        "radius_miles": radius and float(radius.group(1)),
    }
    return {k: v for k, v in fields.items() if v is not None}


async def intake(text: str) -> dict:
    """Free text to workflow fields. The AI reply is used only if it passes the Workflow rules."""
    rows = places()
    items, plans = sorted({p["item"] for p in rows}), sorted({a for p in rows for a in p["accepts"]})
    reply, why = await ask_ai(
        f"Turn the request below into one JSON object with keys {', '.join(FIELDS)}. item must be one of {items}. "
        f"insurance must be one of {plans} or an empty string. max_price and radius_miles are numbers. "
        f"Reply with JSON only.\nRequest: {text}"
    )
    if reply:
        try:
            fields = {k: v for k, v in json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", reply)).items() if k in FIELDS}
            Workflow(**fields)
            return {"fields": fields, "source": "ai", "note": "parsed by AI"}
        except Exception as exc:
            why = f"AI {exc.__class__.__name__}"
    fields = stub_intake(text, rows)
    missing = [f for f in FIELDS if f not in fields]
    note = f"stub model used ({why})" + (f"; defaults kept for {', '.join(missing)}" if missing else "")
    return {"fields": fields, "source": "stub", "note": note}


@app.exception_handler(RequestValidationError)
async def validation_error(_, exc: RequestValidationError) -> JSONResponse:
    # Drop the echoed input: a NaN in it cannot be serialized and would turn a 422 into a 500.
    return JSONResponse(status_code=422, content={"detail": [{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()]})


@app.get("/api/runs")
async def runs() -> dict:
    return {"runs": list(reversed(RUNS.values()))[:25]}


@app.post("/api/workflows")
async def create_workflow(wf: Workflow) -> dict:
    wf_id = uuid.uuid4().hex[:8]
    WORKFLOWS[wf_id] = wf
    return {"id": wf_id, **wf.model_dump()}


@app.post("/api/workflows/intake")
async def intake_route(text: str = Body(..., min_length=1, max_length=500, embed=True)) -> dict:
    """Free text in, workflow fields out. Nothing is saved."""
    result = await intake(text)
    try:
        wf = Workflow(**result["fields"])
    except ValidationError as exc:
        raise HTTPException(422, f"could not build a valid workflow: {exc.errors()[0]['msg']}") from exc
    return {"workflow": wf.model_dump(), "source": result["source"], "note": result["note"]}


@app.post("/api/workflows/{wf_id}/fire")
async def fire(wf_id: str) -> dict:
    if wf_id not in WORKFLOWS:
        raise HTTPException(404, "Workflow not found")
    try:
        result = await run(WORKFLOWS[wf_id])
    except Exception as exc:  # bad price data or a bug: record a failed run, never a stuck one
        msg = exc.detail if isinstance(exc, HTTPException) else f"internal error: {exc.__class__.__name__}"
        result = {"fired": False, "steps": [step("trigger", msg, ok=False)], "top": [], "pairs": [], "summary": ""}
    run_id = uuid.uuid4().hex
    status = "failed" if not all(s["ok"] for s in result["steps"]) else "completed" if result["fired"] else "skipped"
    summary = result["summary"] or result["steps"][-1]["detail"]
    RUNS[run_id] = {"id": run_id, "status": status, "summary": summary, "created_at": datetime.now(timezone.utc).isoformat()}
    return {"run_id": run_id, **result}
