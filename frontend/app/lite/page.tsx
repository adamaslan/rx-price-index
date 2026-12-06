"use client";

// Lite demo: the same job steps as backend/lite/app.py, in plain code.
// "Fake" runs here in the browser. "Real" calls the Lite server on localhost:8105.
import { useState } from "react";
import rows from "../places.json";

type Place = { name: string; kind: string; lat: number; lon: number; item: string; price: number; accepts: string[] };
type Ranked = Place & { miles: number; total: number };
type Job = { status: "running" | "done" | "failed"; steps: string[]; results: Ranked[]; summary: string; error: string; model_used?: string | null };

const PLACES = rows as Place[];
const ITEMS = [...new Set(PLACES.map((p) => p.item))].sort();
const PLANS = [...new Set(PLACES.flatMap((p) => p.accepts))].sort();
const HOME = { lat: 40.7128, lon: -74.006 }; // sample location
const MILE_COST = 0.4; // each mile counts as 40 cents
const REAL = "http://localhost:8105";
const QUESTIONS = ["cheapest cholesterol pills under $20", "I need a chest x-ray", "urgent care under $140", "pizza please"];
const KEYWORDS: Record<string, string> = {
  atorvastatin: "atorvastatin 20 mg", statin: "atorvastatin 20 mg", cholesterol: "atorvastatin 20 mg",
  "x-ray": "chest x-ray", xray: "chest x-ray", urgent: "urgent care visit", doctor: "primary care visit",
  checkup: "primary care visit", physical: "primary care visit",
};

const wait = (ms: number) => new Promise((done) => setTimeout(done, ms));

// Straight-line miles between two points.
function milesFromHome(p: Place): number {
  const toRad = (deg: number) => (deg * Math.PI) / 180;
  const dLat = toRad(p.lat - HOME.lat);
  const dLon = toRad(p.lon - HOME.lon);
  const a = Math.sin(dLat / 2) ** 2 + Math.cos(toRad(HOME.lat)) * Math.cos(toRad(p.lat)) * Math.sin(dLon / 2) ** 2;
  return 2 * 3958.8 * Math.asin(Math.sqrt(a));
}

// Cheapest total first. Total = price + travel.
function rank(item: string, maxPrice: number | null): Ranked[] {
  return PLACES.filter((p) => p.item === item && (maxPrice === null || p.price <= maxPrice))
    .map((p) => {
      const miles = Math.round(milesFromHome(p) * 10) / 10;
      return { ...p, miles, total: Math.round((p.price + MILE_COST * miles) * 100) / 100 };
    })
    .sort((a, b) => a.total - b.total);
}

// No-AI fallback: look for an item name or a keyword in the question.
function guessItem(question: string): string | null {
  const text = question.toLowerCase();
  const byName = ITEMS.find((item) => text.includes(item));
  if (byName) return byName;
  const keyword = Object.keys(KEYWORDS).find((word) => text.includes(word));
  return keyword ? KEYWORDS[keyword] : null;
}

// Reads "under $100" style limits. Returns null when there is none.
function guessMaxPrice(question: string): number | null {
  const match = question.toLowerCase().match(/(?:under|below|less than|max)\s*\$?(\d+)/);
  return match ? Number(match[1]) : null;
}

// Fake run: the same three steps, done in the browser with pauses.
async function fakeJob(question: string, update: (job: Job) => void) {
  const job: Job = { status: "running", steps: [], results: [], summary: "", error: "" };
  update({ ...job });
  await wait(400);
  const item = guessItem(question);
  if (!item) {
    job.status = "failed";
    job.error = `I couldn't tell what you're looking for. Try one of: ${ITEMS.join(", ")}`;
    job.steps.push(`Stopped: ${job.error}`);
    return update({ ...job });
  }
  job.steps.push(`Understood: ${item} (by keyword rules)`);
  update({ ...job });
  await wait(500);

  const maxPrice = guessMaxPrice(question);
  job.results = rank(item, maxPrice);
  const count = job.results.length;
  const limit = maxPrice !== null ? ` at or under $${maxPrice}` : "";
  job.steps.push(`Ranked ${count} ${count === 1 ? "place" : "places"}${limit}`);
  update({ ...job });
  await wait(500);

  const best = job.results[0];
  job.summary = best
    ? `${best.name} is the best deal: $${best.price.toFixed(2)} and ${best.miles} miles away.`
    : `No place lists ${item}${limit}.`;
  job.steps.push("Summary written (by a template)");
  job.status = "done";
  update({ ...job });
}

// Real run: start a job on the Lite server, then check on it every half second.
async function realJob(question: string, update: (job: Job) => void) {
  const start = await fetch(`${REAL}/api/ask`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question }),
  });
  const started = await start.json();
  if (!start.ok) throw new Error(started.detail ?? "The server refused the question.");
  for (let poll = 0; poll < 120; poll += 1) {
    const response = await fetch(`${REAL}/api/jobs/${started.id}`);
    const body = await response.json().catch(() => null);
    if (!response.ok) throw new Error(body?.detail ?? `Job lookup failed (${response.status}).`);
    const job = body as Job;
    update(job);
    if (job.status !== "running") return;
    await wait(500);
  }
  throw new Error("The job did not finish within one minute.");
}

export default function LitePage() {
  const [mode, setMode] = useState<"fake" | "real">("fake");
  const [question, setQuestion] = useState(QUESTIONS[0]);
  const [plan, setPlan] = useState("");
  const [job, setJob] = useState<Job | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");

  async function ask() {
    if (!question.trim()) return setNote("Type a question first.");
    setBusy(true);
    setNote("");
    setJob(null);
    try {
      await (mode === "fake" ? fakeJob : realJob)(question, setJob);
    } catch {
      setNote(`The real demo did not answer at ${REAL}. Start it: cd lite && uvicorn app:app --port 8105`);
    }
    setBusy(false);
  }

  // The plan filter is a browser-only view: the server ignores it.
  const shown = job?.results.filter((p) => !plan || p.accepts.includes(plan)).slice(0, 3) ?? [];
  const summary = job?.error
    ? job.error
    : plan && shown.length === 0
      ? `No places in these results accept ${plan}.`
      : plan && shown[0]
        ? `${shown[0].name} is the best listed match for ${plan}: $${shown[0].price.toFixed(2)}, ${shown[0].miles} miles away.`
        : job?.summary;

  return (
    <main className="mx-auto max-w-3xl space-y-6 p-6">
      <header>
        <p className="text-sm text-dim">Rx Price Index · Lite demo · sample data only</p>
        <h1 className="mt-1 text-3xl font-bold text-ink">Ask a question, get a price</h1>
        <p className="mt-2 text-dim">
          One job runs in three steps: understand the question, rank the prices, write a summary. Insurance is a filter on this page only.
        </p>
      </header>

      <section className="space-y-4 rounded-lg border border-line bg-surface p-5">
        <div className="flex flex-wrap items-center gap-2">
          {(["fake", "real"] as const).map((m) => (
            <button
              key={m}
              type="button"
              aria-pressed={mode === m}
              onClick={() => setMode(m)}
              className={`rounded-md border px-3 py-1.5 text-sm ${mode === m ? "border-neon-blue text-neon-blue" : "border-line text-dim"}`}
            >
              {m === "fake" ? "Fake (in this page)" : "Real (localhost:8105)"}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap gap-2">
          <input
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && ask()}
            className="min-w-0 flex-1 rounded-md border border-line bg-bg px-3 py-2 text-ink"
            aria-label="Your question"
          />
          <button
            type="button"
            onClick={ask}
            disabled={busy}
            className="rounded-md bg-neon-blue px-4 py-2 font-semibold text-bg disabled:opacity-50"
          >
            {busy ? "Working…" : "Ask"}
          </button>
        </div>

        <div className="flex flex-wrap gap-2">
          {QUESTIONS.map((q) => (
            <button
              key={q}
              type="button"
              onClick={() => setQuestion(q)}
              className="rounded-full border border-line px-3 py-1 text-xs text-dim"
            >
              {q}
            </button>
          ))}
        </div>

        <label className="block text-sm text-dim">
          Insurance (demo only)
          <select
            value={plan}
            onChange={(e) => setPlan(e.target.value)}
            className="ml-2 rounded-md border border-line bg-bg px-2 py-1 text-ink"
          >
            <option value="">Any plan</option>
            {PLANS.map((p) => (
              <option key={p} value={p}>{p}</option>
            ))}
          </select>
        </label>

        {note && <p className="text-sm text-neon-red">{note}</p>}

        {job && (
          <div className="space-y-3 border-t border-line pt-4">
            <ol className="space-y-1 text-sm">
              {job.steps.map((step) => (
                <li key={step} className={step.startsWith("Stopped") ? "text-neon-red" : "text-ink"}>
                  {step.startsWith("Stopped") ? "✕ " : "✓ "}
                  {step}
                </li>
              ))}
              {job.status === "running" && <li className="text-dim">… working</li>}
            </ol>
            {summary && (
              <p className="border-l-2 border-neon-blue pl-3 text-ink">{summary}</p>
            )}
            {job.status === "done" && (
              <p className="text-xs text-dim">Model: {job.model_used ?? "plain-rules fallback"}</p>
            )}
            {shown.length > 0 && (
              <table className="w-full text-sm">
                <thead className="text-left text-dim">
                  <tr>
                    <th className="py-1">Place</th>
                    <th className="py-1 text-right">Price</th>
                    <th className="py-1 text-right">Miles</th>
                    <th className="py-1">Plans</th>
                  </tr>
                </thead>
                <tbody>
                  {shown.map((p) => (
                    <tr key={p.name} className="border-t border-line">
                      <td className="py-1.5 text-ink">{p.name}</td>
                      <td className="py-1.5 text-right tabular-nums">${p.price.toFixed(2)}</td>
                      <td className="py-1.5 text-right tabular-nums">{p.miles}</td>
                      <td className="py-1.5 text-xs text-dim">{p.accepts.join(", ") || "none"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        )}
      </section>
    </main>
  );
}
