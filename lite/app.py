"""Rx Price Index Lite: the whole backend in one file.

Run it:   uvicorn app:app --reload --port 8105
Open:     http://localhost:8105

Pressing "Ask" in the page starts a job. The job runs three steps in the
background (understand the question, rank prices, write a summary) and the
page polls the job until it is done. With OPENROUTER_API_KEY set, steps 1 and 3
ask an AI model. Without a key, simple keyword rules and a sentence template
stand in, and the job says so.
"""

import asyncio
import json
import math
import os
import re
import uuid
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

HOME = (40.7128, -74.0060)  # where "you" are (sample location)
MILE_COST = 0.40            # each mile of travel counts as 40 cents
STEP_PAUSE = float(os.getenv("STEP_PAUSE", "0.6"))  # slows the demo so you can watch the steps
AI_URL = "https://openrouter.ai/api/v1/chat/completions"
AI_MODEL = os.getenv("OPENROUTER_MODEL", "nvidia/nemotron-3.5-lightning:free")

PLACES = json.loads(Path(__file__).with_name("places.json").read_text())
ITEMS = sorted({place["item"] for place in PLACES})

# Words a person might type, mapped to the item they mean.
KEYWORDS = {
    "atorvastatin": "atorvastatin 20 mg", "statin": "atorvastatin 20 mg",
    "cholesterol": "atorvastatin 20 mg", "x-ray": "chest x-ray", "xray": "chest x-ray",
    "urgent": "urgent care visit", "doctor": "primary care visit",
    "checkup": "primary care visit", "physical": "primary care visit",
}

JOBS = {}  # job id -> job details. Kept in memory, so a restart clears it.
app = FastAPI(title="Rx Price Index Lite")
# Lets the guide page (a different origin) check that this server is up.
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


# ---------- plain helper functions ----------

def miles_from_home(place):
    """Straight-line distance in miles (the haversine formula)."""
    lat1, lon1 = map(math.radians, HOME)
    lat2, lon2 = math.radians(place["lat"]), math.radians(place["lon"])
    a = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 3958.8 * math.asin(math.sqrt(a))


def rank(item, max_price=None):
    """Every place that lists the item, cheapest total first. Total = price + travel."""
    rows = []
    for place in PLACES:
        if place["item"] != item:
            continue
        if max_price is not None and place["price"] > max_price:
            continue
        miles = round(miles_from_home(place), 1)
        total = round(place["price"] + MILE_COST * miles, 2)
        rows.append({**place, "miles": miles, "total": total})
    return sorted(rows, key=lambda row: row["total"])


def guess_item(question):
    """No-AI fallback: look for an item name or a known keyword in the question."""
    text = question.lower()
    for item in ITEMS:
        if item in text:
            return item
    for word, item in KEYWORDS.items():
        if word in text:
            return item
    return None


def guess_max_price(question):
    """Finds "under $100" style limits. Returns None when there is no limit."""
    match = re.search(r"(?:under|below|less than|max)\s*\$?(\d+)", question.lower())
    return float(match.group(1)) if match else None


async def ask_ai(prompt):
    """Ask the AI model. Returns None when there is no key or the call fails."""
    key = os.getenv("OPENROUTER_API_KEY")
    if not key:
        return None
    if not AI_MODEL.endswith(":free"):
        print("AI call skipped: OPENROUTER_MODEL must end in ':free'")
        return None
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            reply = await client.post(
                AI_URL,
                headers={"Authorization": f"Bearer {key}"},
                json={"model": AI_MODEL, "messages": [{"role": "user", "content": prompt}]},
            )
            reply.raise_for_status()
            return reply.json()["choices"][0]["message"]["content"].strip() or None
    except Exception:
        print("Free OpenRouter model request failed; using the plain-rules fallback.")
        return None


# ---------- the background job ----------

def add_step(job, text):
    job["steps"].append(text)
    print(f"[job {job['id']}] {text}")


async def run_job(job):
    try:
        # Step 1: understand the question.
        prompt = f"Which one of these does the request ask about: {ITEMS}? Reply with the exact name only.\nRequest: {job['question']}"
        answer = await ask_ai(prompt)
        if answer:
            job["model_used"] = AI_MODEL
        item = answer if answer in ITEMS else guess_item(job["question"])
        used = "AI" if answer in ITEMS else "keyword rules"
        if item is None:
            raise ValueError(f"I couldn't tell what you're looking for. Try one of: {', '.join(ITEMS)}")
        job["item"] = item
        add_step(job, f"Understood: {item} (by {used})")
        await asyncio.sleep(STEP_PAUSE)

        # Step 2: rank the prices.
        max_price = guess_max_price(job["question"])
        job["results"] = rank(item, max_price)
        count = len(job["results"])
        limit = f" at or under ${max_price:g}" if max_price else ""
        add_step(job, f"Ranked {count} {'place' if count == 1 else 'places'}{limit}")
        await asyncio.sleep(STEP_PAUSE)

        # Step 3: write a short summary.
        top = job["results"][:3]
        if not top:
            job["summary"] = f"No place lists {item}{limit}."
        else:
            facts = [f"{r['name']}: ${r['price']:.2f}, {r['miles']} miles" for r in top]
            ai_text = await ask_ai(f"In two plain sentences, tell a shopper which is the best deal for {item}. Facts: {facts}. No medical advice.")
            if ai_text:
                job["model_used"] = AI_MODEL
            best = top[0]
            job["summary"] = ai_text or f"{best['name']} is the best deal: ${best['price']:.2f} and {best['miles']} miles away."
            used = "AI" if ai_text else "a template"
        add_step(job, f"Summary written (by {used if top else 'a template'})")
        job["status"] = "done"
    except Exception as error:
        job["status"] = "failed"
        job["error"] = str(error)
        add_step(job, f"Stopped: {error}")


# ---------- the API ----------

class Question(BaseModel):
    question: str


@app.get("/api/prices")
def all_prices():
    """Every price, grouped by item, for the price board."""
    return {item: rank(item) for item in ITEMS}


@app.post("/api/ask")
async def ask(body: Question):
    question = body.question.strip()
    if not question:
        raise HTTPException(400, "Type a question first.")
    job = {"id": uuid.uuid4().hex[:8], "question": question[:300], "status": "running",
           "steps": [], "item": None, "results": [], "summary": "", "error": "", "model_used": None,
           "ai": bool(os.getenv("OPENROUTER_API_KEY"))}
    JOBS[job["id"]] = job
    asyncio.create_task(run_job(job))  # start the job, answer right away
    return {"id": job["id"]}


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str):
    if job_id not in JOBS:
        raise HTTPException(404, "No job with that id.")
    return JOBS[job_id]


# Serve index.html and app.js from the static folder. This line goes last.
app.mount("/", StaticFiles(directory=Path(__file__).with_name("static"), html=True), name="static")
